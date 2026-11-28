"""Photo attachments for confessions and marketplace ads."""

from sqlalchemy import select

from app.bot.callbacks import AdmCB, ConfCB, FormCB, MkCB, Nav, RepCB
from app.core import texts
from app.core.constants import CAPTION_MAX, CONFESSION_PHOTO_MAX_LEN
from app.models import Advertisement, Confession
from tests.conftest import SUPER_ADMIN
from tests.test_confessions_moderation import SECRET, _submit_via_bot
from tests.test_marketplace import _post_ad


async def _open_confession_photo_step(c, text=SECRET):
    await c.send("/start")
    await c.click(Nav(to="confess").pack())
    await c.click(ConfCB(action="new", kind="confession").pack())
    await c.send(text)
    assert texts.CONFESS_PHOTO_PROMPT.splitlines()[0] in c.last_text


async def test_confession_with_photo_reviewed_and_published_anonymously(make_client, factory, tg, errors):
    user = make_client(8501, "Huda", "huda_sd")
    await _open_confession_photo_step(user)
    await user.send_photo("CONF_PIC")
    assert texts.PHOTO_ATTACHED in user.last_text  # preview mentions the photo
    await user.click(FormCB(action="ok").pack())
    assert texts.CONFESS_SUBMITTED in user.last_text
    async with factory() as s:
        conf = await s.scalar(select(Confession))
        assert conf.photo_file_id == "CONF_PIC"  # the largest size is stored, not the thumbnail

    admin = make_client(SUPER_ADMIN)
    await admin.send("/admin")
    await admin.click(AdmCB(s="mod", a="next", x="c").pack())
    review = tg.photos(SUPER_ADMIN)[-1]
    assert review.photo == "CONF_PIC" and SECRET in review.caption
    for leak in ("8501", "Huda", "huda_sd"):
        assert leak not in review.caption
    assert any("انشر" in b.text for row in review.reply_markup.inline_keyboard for b in row)

    await admin.click(AdmCB(s="mod", a="ok", id=1, x="c").pack(), on_photo=True)
    posts = tg.photos(-1001)
    assert len(posts) == 1 and not tg.sent(-1001, kinds=("SendMessage",))
    post = posts[0]
    assert post.photo == "CONF_PIC" and SECRET in post.caption and len(post.caption) <= CAPTION_MAX
    for leak in ("8501", "Huda", "huda_sd"):
        assert leak not in post.caption
    assert post.reply_markup.inline_keyboard[-1][0].callback_data == RepCB(target="confession", id=1).pack()
    async with factory() as s:
        assert (await s.get(Confession, 1)).channel_chat_id == -1001
    assert not errors


async def test_long_text_with_photo_rejected_but_photo_can_be_skipped(make_client, factory):
    c = make_client(8502)
    long_text = "ا" * (CONFESSION_PHOTO_MAX_LEN + 50) + " قصة طويلة"
    await _open_confession_photo_step(c, long_text)
    await c.send_photo("BIG")
    assert texts.PHOTO_TEXT_TOO_LONG.format(n=CONFESSION_PHOTO_MAX_LEN) in c.last_text
    await c.click(FormCB(action="skip").pack())
    await c.click(FormCB(action="ok").pack())
    assert texts.CONFESS_SUBMITTED in c.last_text
    async with factory() as s:
        conf = await s.scalar(select(Confession))
        assert conf.photo_file_id is None and len(conf.content) > CONFESSION_PHOTO_MAX_LEN


async def test_image_file_rejected_and_text_at_photo_step_reprompts(make_client, factory, tg):
    c = make_client(8503)
    await _open_confession_photo_step(c)
    await c.send_document("FILE_WITH_EXIF")
    assert tg.sent(8503)[-1].text == texts.FORM_PHOTO_AS_FILE
    await c.send("بدل الصورة دي كلام")
    assert texts.FORM_NEED_PHOTO in c.last_text
    await c.send_photo("OK_PIC")
    await c.click(FormCB(action="ok").pack())
    async with factory() as s:
        assert (await s.scalar(select(Confession))).photo_file_id == "OK_PIC"


async def test_album_uses_first_photo_and_ignores_rest_silently(make_client, factory, tg):
    c = make_client(8504)
    await _open_confession_photo_step(c)
    await c.send_photo("ALBUM_1", media_group_id="g1")
    before = len(tg.sent(8504))
    await c.send_photo("ALBUM_2", media_group_id="g1")
    await c.send_photo("ALBUM_3", media_group_id="g1")
    assert len(tg.sent(8504)) == before  # no error spam for the other album items
    await c.click(FormCB(action="ok").pack())
    async with factory() as s:
        assert (await s.scalar(select(Confession))).photo_file_id == "ALBUM_1"


async def test_photo_sent_at_a_text_step_is_refused(make_client, factory, tg):
    c = make_client(8505)
    await c.send("/start")
    await c.click(Nav(to="confess").pack())
    await c.click(ConfCB(action="new", kind="confession").pack())
    await c.send_photo("TOO_EARLY")
    assert tg.sent(8505)[-1].text == texts.FORM_NEED_TEXT
    async with factory() as s:
        assert await s.scalar(select(Confession)) is None


async def test_ad_with_photo_end_to_end_and_caption_limit(make_client, factory, tg, errors):
    seller = make_client(9101, "Seller")
    long_desc = "مواصفات ممتازة " * 50  # ~750 chars: the caption must still fit 1024
    await _post_ad(seller, photo="AD_PIC", description=long_desc[:790])
    assert texts.AD_SUBMITTED in seller.last_text
    async with factory() as s:
        assert (await s.scalar(select(Advertisement))).photo_file_id == "AD_PIC"

    admin = make_client(SUPER_ADMIN)
    await admin.send("/admin")
    await admin.click(AdmCB(s="mod", a="next", x="a").pack())
    assert tg.photos(SUPER_ADMIN)[-1].photo == "AD_PIC"
    await admin.click(AdmCB(s="mod", a="ok", id=1, x="a").pack(), on_photo=True)
    post = tg.photos(-1002)[0]
    assert post.photo == "AD_PIC" and len(post.caption) <= CAPTION_MAX and "…" in post.caption
    urls = [b.url for row in post.reply_markup.inline_keyboard for b in row if b.url]
    assert urls == ["https://t.me/wensa_bot?start=ad_1"]

    buyer = make_client(9102)
    await buyer.send("/start")
    await buyer.click(MkCB(action="cat", cat="electronics").pack())
    await buyer.click(MkCB(action="view", cat="electronics", id=1).pack())
    shown = tg.photos(9102)[-1]
    assert shown.photo == "AD_PIC"
    assert any("تواصل" in b.text for row in shown.reply_markup.inline_keyboard for b in row)
    # going back from the photo replaces it with the text list (photo message deleted, no edit error)
    await buyer.click(MkCB(action="cat", cat="electronics").pack(), on_photo=True)
    assert any(type(c).__name__ == "DeleteMessage" and c.chat_id == 9102 for c in buyer.new_calls)
    assert "إلكترونيات" in buyer.last_text
    assert not errors


async def test_reported_photo_content_shows_photo_to_moderator(make_client, factory, tg):
    from aiogram.types import Chat

    await _submit_via_bot(make_client(8506), photo="REPORTED_PIC")
    admin = make_client(SUPER_ADMIN)
    await admin.send("/admin")
    await admin.click(AdmCB(s="mod", a="ok", id=1, x="c").pack())
    await make_client(8507).click(RepCB(target="confession", id=1).pack(), chat=Chat(id=-1001, type="channel"))
    await admin.click(AdmCB(s="rep", a="view", id=1, x="confession").pack())
    shown = tg.photos(SUPER_ADMIN)[-1]
    assert shown.photo == "REPORTED_PIC" and "بلاغ" in shown.caption
    await admin.click(AdmCB(s="rep", a="rm", id=1, x="confession").pack(), on_photo=True)
    assert any(type(c).__name__ == "DeleteMessage" and c.chat_id == -1001 for c in tg.calls)
