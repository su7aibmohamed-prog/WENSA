from sqlalchemy import func, select

from app.bot.callbacks import AdmCB, ConfCB, FormCB, Nav, RepCB
from app.core import texts
from app.core.enums import ConfessionKind, ContentStatus, Role
from app.models import AuditLog, Confession, ModerationQueue, Report
from app.services import confessions
from app.services.admins import add_admin
from tests.conftest import SUPER_ADMIN
from tests.helpers import get_user, make_user

SECRET = "أنا بحب بت الجيران من زمان وما قدرت أقول ليها"


async def _submit_via_bot(c, text=SECRET, kind="confession", photo: str | None = None):
    await c.send("/start")
    await c.click(Nav(to="confess").pack())
    await c.click(ConfCB(action="new", kind=kind).pack())
    await c.send(text)
    if texts.CONFESS_PHOTO_PROMPT.splitlines()[0] in c.last_text:
        if photo:
            await c.send_photo(photo)
        else:
            await c.click(FormCB(action="skip").pack())
    if "راجع قبل الإرسال" in c.last_text:
        await c.click(FormCB(action="ok").pack())


async def test_user_confession_flow_creates_pending_queue_item(make_client, factory, tg, errors):
    c = make_client(8001, "Secretive", "secret_user")
    await _submit_via_bot(c)
    assert texts.CONFESS_SUBMITTED in c.last_text
    async with factory() as s:
        conf = await s.scalar(select(Confession))
        assert conf.status == ContentStatus.PENDING and conf.kind == "confession"
        q = await s.scalar(select(ModerationQueue))
        assert (q.item_type, q.item_id, q.status) == ("confession", conf.id, "pending")
    # staff alerted without identity
    alert = [m for m in tg.sent(SUPER_ADMIN) if "مشاركة مجهولة جديدة" in (m.text or "")]
    assert alert and "8001" not in alert[0].text and "Secretive" not in alert[0].text
    assert not errors


async def test_filter_blocks_links_phones_short_and_duplicates(make_client, factory):
    c = make_client(8002)
    for bad, expected in [
        ("شوفوا قناتي https://t.me/xyz عشان تعرفوا", texts.FILTER_LINKS),
        ("كلموني على @myhandle123 لو عايزين", texts.FILTER_LINKS),
        ("رقمي ٠٩١٢٣٤٥٦٧٨ اتصلوا بيا", texts.FILTER_PHONE),
    ]:
        await _submit_via_bot(c, bad)
        assert expected in c.last_text
        await c.click(FormCB(action="cancel").pack())
    await _submit_via_bot(c, "قصير")
    assert texts.FORM_TOO_SHORT.format(n=10) in c.last_text
    await c.click(FormCB(action="cancel").pack())
    await _submit_via_bot(c)
    await _submit_via_bot(c)
    assert texts.FILTER_DUPLICATE in c.last_text, (c.alerts(), [type(x).__name__ for x in c.new_calls])
    async with factory() as s:
        assert await s.scalar(select(func.count(Confession.id))) == 1


async def test_confession_rate_limit(make_client, factory):
    c = make_client(8003)
    for i in range(3):
        await _submit_via_bot(c, f"{SECRET} رقم {'ا' * (i + 1)}ب")
        assert texts.CONFESS_SUBMITTED in c.last_text
    await c.click(ConfCB(action="new", kind="confession").pack())
    assert texts.RATE_LIMITED in c.alerts()
    async with factory() as s:
        assert await s.scalar(select(func.count(Confession.id))) == 3


async def test_admin_approval_publishes_anonymously_and_rewards(make_client, factory, tg, errors):
    user = make_client(8004, "Fatima", "fatima_sd")
    await _submit_via_bot(user)
    admin = make_client(SUPER_ADMIN, "Boss")
    await admin.send("/admin")
    await admin.click(AdmCB(s="mod", a="next", x="c").pack())
    review_text = admin.last_text
    assert SECRET in review_text
    for leak in ("8004", "Fatima", "fatima_sd"):
        assert leak not in review_text  # moderators never see identity
    await admin.press("انشر")
    posts = tg.sent(-1001)
    assert len(posts) == 1
    post = posts[0]
    assert SECRET in post.text and "#1" in post.text
    for leak in ("8004", "Fatima", "fatima_sd"):
        assert leak not in post.text
    assert post.reply_markup.inline_keyboard[-1][0].callback_data == RepCB(target="confession", id=1).pack()
    notice = [m for m in tg.sent(8004) if "اتنشرت" in (m.text or "")]
    assert notice
    u = await get_user(factory, 8004)
    assert u.points == 15
    async with factory() as s:
        conf = await s.get(Confession, 1)
        assert conf.status == ContentStatus.APPROVED and conf.channel_chat_id == -1001
        assert await s.scalar(select(func.count()).where(AuditLog.action == "confession.approve")) == 1
    # approving again is impossible (idempotent)
    await admin.click(AdmCB(s="mod", a="ok", id=1, x="c").pack())
    assert any("اتراجع قبل كده" in a for a in admin.alerts())
    assert len(tg.sent(-1001, kinds=("SendMessage",))) == 1
    assert (await get_user(factory, 8004)).points == 15
    assert not errors


async def test_reject_notifies_with_reason(make_client, factory, tg):
    await _submit_via_bot(make_client(8005))
    admin = make_client(SUPER_ADMIN)
    await admin.send("/admin")
    await admin.click(AdmCB(s="mod", a="rj", id=1, x="c").pack())
    await admin.click(AdmCB(s="mod", a="rjr", id=1, x="c.privacy").pack())
    assert "اترفض" in admin.last_text
    msg = [m.text for m in tg.sent(8005) if "ما اتنشرت" in (m.text or "")]
    assert msg and texts.REJECT_REASONS["privacy"] in msg[0]
    assert not tg.sent(-1001)
    assert (await get_user(factory, 8005)).points == 0


async def test_publish_failure_keeps_item_pending(make_client, factory, tg):
    await _submit_via_bot(make_client(8006))
    tg.blocked.add(-1001)  # bot lost channel permissions
    admin = make_client(SUPER_ADMIN)
    await admin.send("/admin")
    await admin.click(AdmCB(s="mod", a="ok", id=1, x="c").pack())
    assert any("صلاحية" in a for a in admin.alerts())
    async with factory() as s:
        assert (await s.get(Confession, 1)).status == ContentStatus.PENDING
    assert (await get_user(factory, 8006)).points == 0


async def test_ban_sender_from_queue_without_revealing(make_client, factory):
    sender = make_client(8007)
    await _submit_via_bot(sender)
    admin = make_client(SUPER_ADMIN)
    await admin.send("/admin")
    await admin.click(AdmCB(s="mod", a="ban2", id=1, x="c").pack())
    assert "اتحظر" in admin.last_text and "8007" not in admin.last_text
    assert (await get_user(factory, 8007)).is_banned
    await sender.send("/start")
    assert sender.last_text == texts.BANNED


async def test_reveal_identity_super_admin_only_and_audited(make_client, factory):
    await _submit_via_bot(make_client(8008))
    async with factory() as s:
        await add_admin(s, SUPER_ADMIN, 2001, Role.MODERATOR)
        await s.commit()
    mod = make_client(2001)
    await mod.send("/admin")
    await mod.click(AdmCB(s="mod", a="next", x="c").pack())
    assert not any("كشف" in label for label, _, _ in mod.buttons())
    await mod.click(AdmCB(s="mod", a="reveal", id=1, x="c").pack())
    assert not any("8008" in a for a in mod.alerts())
    boss = make_client(SUPER_ADMIN)
    await boss.send("/admin")
    await boss.click(AdmCB(s="mod", a="reveal", id=1, x="c").pack())
    assert any("8008" in a for a in boss.alerts())
    async with factory() as s:
        assert await s.scalar(select(func.count()).where(AuditLog.action == "confession.reveal_identity")) == 1


async def test_html_is_escaped_in_channel_posts(session):
    u = await make_user(session, 8009)
    conf = await confessions.submit(session, u, ConfessionKind.CONFESSION, "<b>bold</b> <script>alert(1)</script> نص")
    rendered = confessions.render_public(conf)
    assert "<script>" not in rendered and "&lt;script&gt;" in rendered


async def test_reports_dedup_flag_and_removal(make_client, factory, tg):
    await _submit_via_bot(make_client(8010))
    admin = make_client(SUPER_ADMIN)
    await admin.send("/admin")
    await admin.click(AdmCB(s="mod", a="ok", id=1, x="c").pack())
    from aiogram.types import Chat

    channel = Chat(id=-1001, type="channel")
    reporters = [make_client(8100 + i) for i in range(3)]
    await reporters[0].click(RepCB(target="confession", id=1).pack(), chat=channel)
    assert texts.REPORT_THANKS in reporters[0].alerts()
    await reporters[0].click(RepCB(target="confession", id=1).pack(), chat=channel)
    assert texts.REPORT_DUP in reporters[0].alerts()
    before = len(tg.sent(SUPER_ADMIN))
    for r in reporters[1:]:
        await r.click(RepCB(target="confession", id=1).pack(), chat=channel)
    flagged = [m for m in tg.sent(SUPER_ADMIN)[before:] if "حد البلاغات" in (m.text or "")]
    assert len(flagged) == 1
    async with factory() as s:
        assert await s.scalar(select(func.count(Report.id))) == 3
    await admin.click(AdmCB(s="rep").pack())
    await admin.click(AdmCB(s="rep", a="view", id=1, x="confession").pack())
    await admin.click(AdmCB(s="rep", a="rm", id=1, x="confession").pack())
    assert any(type(c).__name__ == "DeleteMessage" and c.chat_id == -1001 for c in tg.calls)
    async with factory() as s:
        assert (await s.get(Confession, 1)).status == ContentStatus.REMOVED
        assert await s.scalar(select(func.count()).where(Report.status == "open")) == 0
