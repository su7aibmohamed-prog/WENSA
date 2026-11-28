from datetime import timedelta

from sqlalchemy import select

from app.bot.callbacks import AdmCB, FormCB, MkCB, Nav
from app.core import texts
from app.core.enums import ContentStatus
from app.models import Advertisement
from app.services import marketplace
from app.utils.timeutil import now_utc
from tests.conftest import SUPER_ADMIN


async def _post_ad(c, contact_index: int = 1, title="آيفون 13 نضيف", photo: str | None = None,
                   description: str = "الجهاز بحالة ممتازة مع الشاحن والكرتونة") -> None:
    await c.send("/start")
    await c.click(Nav(to="market").pack())
    await c.click(MkCB(action="new").pack())
    await c.click(FormCB(action="pick", i=0).pack())          # electronics
    await c.send(title)
    await c.send(description)
    if photo:
        await c.send_photo(photo)
    else:
        await c.click(FormCB(action="skip").pack())            # photo
    await c.click(FormCB(action="skip").pack())                # price
    await c.click(FormCB(action="skip").pack())                # city
    await c.click(FormCB(action="pick", i=contact_index).pack())  # 0=username, 1=relay
    if "راجع قبل الإرسال" in c.last_text:
        await c.click(FormCB(action="ok").pack())


async def test_ad_submission_review_publish_and_relay_contact(make_client, factory, tg, errors):
    seller = make_client(9001, "Seller")
    await _post_ad(seller)
    assert texts.AD_SUBMITTED in seller.last_text
    async with factory() as s:
        ad = await s.scalar(select(Advertisement))
        assert ad.status == ContentStatus.PENDING and ad.contact_method == "relay" and ad.expires_at is None

    # Not visible to buyers before approval
    buyer = make_client(9002, "Buyer", "buyer_sd")
    await buyer.send("/start")
    await buyer.click(MkCB(action="cat", cat="electronics").pack())
    assert texts.NOTHING_HERE in buyer.last_text

    admin = make_client(SUPER_ADMIN)
    await admin.send("/admin")
    await admin.click(AdmCB(s="mod", a="next", x="a").pack())
    assert "مراجعة إعلان" in admin.last_text
    await admin.press("انشر")
    post = tg.sent(-1002, kinds=("SendMessage",))[0]
    urls = [b.url for row in post.reply_markup.inline_keyboard for b in row if b.url]
    assert urls == ["https://t.me/wensa_bot?start=ad_1"]
    assert "9001" not in post.text and "Seller" not in post.text
    async with factory() as s:
        ad = await s.get(Advertisement, 1)
        assert ad.status == ContentStatus.APPROVED and ad.expires_at > now_utc() + timedelta(days=29)

    # Buyer contacts seller through the bot after explicit consent
    await buyer.send("/start ad_1")
    assert "موافق" in buyer.last_text
    await buyer.press("موافق")
    await buyer.send("السلام عليكم، لسه متوفر؟")
    assert texts.CONTACT_SENT in buyer.last_text
    to_seller = [m.text for m in tg.sent(9001) if "رسالة جديدة بخصوص إعلانك" in (m.text or "")]
    assert to_seller and "لسه متوفر" in to_seller[0] and "tg://user?id=9002" in to_seller[0]

    # Seller cannot contact themselves
    await seller.send("/start ad_1")
    assert "ده إعلانك" in seller.last_text
    assert not errors


async def test_username_contact_requires_username(make_client, factory):
    c = make_client(9003, "NoUsername", None)
    await _post_ad(c, contact_index=0)
    assert texts.AD_NEED_USERNAME in c.last_text
    async with factory() as s:
        assert await s.scalar(select(Advertisement)) is None


async def test_ad_with_phone_rejected(make_client, factory):
    c = make_client(9004)
    await _post_ad(c, title="بيع عربية 0912345678")
    assert texts.FILTER_PHONE in c.last_text


async def test_expiry_and_withdraw(make_client, factory, tg):
    seller = make_client(9005, "S", "seller5")
    await _post_ad(seller, contact_index=0)
    admin = make_client(SUPER_ADMIN)
    await admin.send("/admin")
    await admin.click(AdmCB(s="mod", a="ok", id=1, x="a").pack())
    post = tg.sent(-1002, kinds=("SendMessage",))[0]
    assert "@seller5" in post.text
    async with factory() as s:
        ad = await s.get(Advertisement, 1)
        ad.expires_at = now_utc() - timedelta(minutes=1)
        await s.commit()
    async with factory() as s:
        expired = await marketplace.expire_due(s)
        await s.commit()
        assert [a.id for a in expired] == [1]
        assert await marketplace.get_active(s, 1) is None
    # withdraw a pending ad removes it from the queue
    await _post_ad(seller, contact_index=1, title="شاشة سامسونج")
    await seller.click(MkCB(action="withdraw", id=2).pack())
    async with factory() as s:
        assert (await s.get(Advertisement, 2)).status == ContentStatus.REMOVED
    # someone else's ad cannot be withdrawn
    other = make_client(9006)
    await other.send("/start")
    await other.click(MkCB(action="withdraw", id=1).pack())
    assert texts.EXPIRED_BUTTON in other.alerts()
