import io

import httpx2
import pytest
from PIL import Image

from app.safe_fetch import MAX_REDIRECTS, PhotoRefused, fetch_photo

PHOTO = "https://down-sg.img.susercontent.com/file/abc.jpg"


def jpeg_bytes(size=(400, 300)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, "tan").save(buf, format="JPEG")
    return buf.getvalue()


def public_resolver(host):
    return ["8.8.8.8"]


def client_for(handler) -> tuple[httpx2.Client, list[str]]:
    """A fake internet. Records every URL the code actually requested."""
    requested = []

    def record(request):
        requested.append(str(request.url))
        return handler(request)
    return httpx2.Client(transport=httpx2.MockTransport(record)), requested


def ok_photo(request):
    return httpx2.Response(200, headers={"content-type": "image/jpeg"}, content=jpeg_bytes())


@pytest.mark.parametrize("content_type", ["image/jpg", "image/pjpeg", "image/jpeg; charset=binary"])
def test_non_standard_jpeg_labels_are_accepted(content_type):
    # Lazada's image server sends image/jpg. The file itself is still checked by decoding it.
    client, _ = client_for(lambda r: httpx2.Response(200, headers={"content-type": content_type},
                                                     content=jpeg_bytes()))
    assert fetch_photo(PHOTO, client, public_resolver)[:2] == b"\xff\xd8"


def test_a_page_labelled_as_a_jpeg_is_still_refused():
    client, _ = client_for(lambda r: httpx2.Response(200, headers={"content-type": "image/jpg"},
                                                     content=b"<html><script>x</script></html>"))
    with pytest.raises(PhotoRefused, match="readable image"):
        fetch_photo(PHOTO, client, public_resolver)


def test_downloads_and_reencodes_a_shop_photo():
    client, requested = client_for(ok_photo)
    data = fetch_photo(PHOTO, client, public_resolver)
    assert data[:2] == b"\xff\xd8"  # a JPEG
    assert requested == [PHOTO]


@pytest.mark.parametrize(("url", "reason"), [
    ("http://down-sg.img.susercontent.com/a.jpg", "plain https://"),        # not https
    ("https://down-sg.img.susercontent.com:8443/a.jpg", "plain https://"),  # odd port
    ("https://user:pw@img.lazcdn.com/a.jpg", "plain https://"),             # credentials
    ("https://localhost/a.jpg", "Shopee, Lazada or IKEA"),
    ("https://127.0.0.1/a.jpg", "Shopee, Lazada or IKEA"),
    ("https://169.254.169.254/latest/meta-data/", "Shopee, Lazada or IKEA"),  # cloud metadata
    ("https://[::1]/a.jpg", "Shopee, Lazada or IKEA"),
    ("https://evil.example/a.jpg", "Shopee, Lazada or IKEA"),
    ("https://susercontent.com.evil.example/a.jpg", "Shopee, Lazada or IKEA"),  # look-alike
    ("https://evilsusercontent.com/a.jpg", "Shopee, Lazada or IKEA"),           # look-alike
    ("https://other.alicdn.com/a.jpg", "Shopee, Lazada or IKEA"),  # not Lazada's part of it
    ("file:///etc/passwd", "plain https://"),
    ("https://img.lazcdn.com/" + "a" * 2100, "too long"),
])
def test_refused_before_any_request(url, reason):
    client, requested = client_for(ok_photo)
    with pytest.raises(PhotoRefused, match=reason):
        fetch_photo(url, client, public_resolver)
    assert requested == []


@pytest.mark.parametrize("address", [
    "127.0.0.1", "10.0.0.5", "192.168.1.1", "172.17.0.1", "169.254.169.254",
    "100.64.0.1", "0.0.0.0", "::1", "fd00::1", "fe80::1%eth0", "::ffff:127.0.0.1",
])
def test_allowed_name_pointing_at_a_private_address_is_refused(address):
    client, requested = client_for(ok_photo)
    with pytest.raises(PhotoRefused, match="private address"):
        fetch_photo(PHOTO, client, lambda host: ["8.8.8.8", address])  # one bad one is enough
    assert requested == []


def test_redirects_are_checked_again():
    def handler(request):
        return httpx2.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})
    client, requested = client_for(handler)
    with pytest.raises(PhotoRefused):
        fetch_photo(PHOTO, client, public_resolver)
    assert requested == [PHOTO]  # the metadata address was never requested


def test_redirect_to_another_shop_image_server_is_followed():
    other = "https://img.lazcdn.com/g/p/x.jpg"

    def handler(request):
        if str(request.url) == PHOTO:
            return httpx2.Response(301, headers={"location": other})
        return ok_photo(request)
    client, requested = client_for(handler)
    fetch_photo(PHOTO, client, public_resolver)
    assert requested == [PHOTO, other]


def test_redirect_loops_stop():
    client, requested = client_for(lambda r: httpx2.Response(302, headers={"location": PHOTO}))
    with pytest.raises(PhotoRefused, match="Too many redirects"):
        fetch_photo(PHOTO, client, public_resolver)
    assert len(requested) == MAX_REDIRECTS + 1


@pytest.mark.parametrize(("response", "reason"), [
    (httpx2.Response(404), "didn't send the photo"),
    (httpx2.Response(200, headers={"content-type": "text/html"}, content=b"<html>"), "isn't a photo"),
    (httpx2.Response(200, headers={"content-type": "image/svg+xml"}, content=b"<svg/>"), "isn't a photo"),
    (httpx2.Response(200, headers={"content-type": "image/jpeg"}, content=b"not really a jpeg"),
     "readable image"),
])
def test_bad_replies_are_refused(response, reason):
    client, _ = client_for(lambda r: response)
    with pytest.raises(PhotoRefused, match=reason):
        fetch_photo(PHOTO, client, public_resolver)


def test_huge_photos_are_cut_off():
    declared = httpx2.Response(200, headers={"content-type": "image/jpeg", "content-length": "999999999"},
                               content=b"x")
    client, _ = client_for(lambda r: declared)
    with pytest.raises(PhotoRefused, match="too large"):
        fetch_photo(PHOTO, client, public_resolver)

    # No size header: stops reading once past the cap.
    endless = httpx2.Response(200, headers={"content-type": "image/jpeg"},
                              content=iter([b"x" * 1_000_000] * 10))
    client, _ = client_for(lambda r: endless)
    with pytest.raises(PhotoRefused, match="too large"):
        fetch_photo(PHOTO, client, public_resolver)


def test_network_errors_become_a_plain_message():
    def broken(request):
        raise httpx2.ConnectError("down")
    client, _ = client_for(broken)
    with pytest.raises(PhotoRefused, match="Couldn't download"):
        fetch_photo(PHOTO, client, public_resolver)


@pytest.mark.parametrize("host", ["img.lazcdn.com", "sg-live-01.slatic.net", "www.ikea.com",
                                  "down-my.img.susercontent.com", "laz-img-sg.alicdn.com"])
def test_each_shop_image_server_is_allowed(host):
    client, requested = client_for(ok_photo)
    fetch_photo(f"https://{host}/p/x.jpg", client, public_resolver)
    assert len(requested) == 1
