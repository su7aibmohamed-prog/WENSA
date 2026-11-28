from tests.conftest import UNHANDLED


async def test_start_registers_user_and_shows_menu(make_client, tg, errors, session):
    c = make_client(5001, "Ahmed", "ahmed")
    result = await c.send("/start")
    assert result is not UNHANDLED
    assert not errors
    assert "أهلاً بيك في وَنَسَة" in c.last_text
    assert len(c.buttons()) == 11
