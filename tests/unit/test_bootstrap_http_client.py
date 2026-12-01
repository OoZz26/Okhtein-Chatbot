from app.bootstrap.whatsapp import _http_client, close_http_client


async def test_the_shared_waha_client_is_one_instance_and_closed_on_shutdown() -> None:
    _http_client.cache_clear()
    client = _http_client()
    assert _http_client() is client

    await close_http_client()

    assert client.is_closed


async def test_closing_without_ever_creating_the_client_is_a_no_op() -> None:
    _http_client.cache_clear()
    await close_http_client()
    assert _http_client.cache_info().currsize == 0
