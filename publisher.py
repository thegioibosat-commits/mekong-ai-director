"""Đăng video đa nền tảng: Facebook / TikTok / YouTube / Instagram / Zalo.

Thông tin kết nối chỉ đọc từ biến môi trường máy chủ (Railway Variables),
không bao giờ gửi ra giao diện hay ghi log. Nền tảng chưa kết nối thì báo
lỗi rõ ràng, tuyệt đối không giả thành công: chỉ trả URL bài đăng khi nền
tảng xác nhận thật.
"""
import json, mimetypes, os, time, urllib.error, urllib.parse, urllib.request
import uuid
from pathlib import Path

PLATFORMS = {
    "facebook": {
        "label": "Facebook",
        "env": ["FACEBOOK_PAGE_ID", "FACEBOOK_PAGE_ACCESS_TOKEN"],
        "guide": "Đăng Reels qua Fanpage (API không đăng Reels lên trang cá nhân). "
                 "Cần Fanpage + Page Access Token quyền đăng video. Đặt 2 biến "
                 "FACEBOOK_PAGE_ID và FACEBOOK_PAGE_ACCESS_TOKEN trong Railway Variables.",
    },
    "tiktok": {
        "label": "TikTok",
        "env": ["TIKTOK_ACCESS_TOKEN"],
        "guide": "Cần app TikTok Content Posting API đã duyệt + access token của tài khoản. "
                 "Đặt biến TIKTOK_ACCESS_TOKEN trong Railway Variables.",
    },
    "youtube": {
        "label": "YouTube",
        "env": ["YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"],
        "guide": "Cần Google OAuth của kênh YouTube (client id/secret + refresh token, "
                 "quyền youtube.upload). Đặt 3 biến YOUTUBE_CLIENT_ID, "
                 "YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN trong Railway Variables.",
    },
    "instagram": {
        "label": "Instagram",
        "env": ["INSTAGRAM_USER_ID", "INSTAGRAM_ACCESS_TOKEN"],
        "guide": "Đăng Reels cần tài khoản Instagram Business/Creator nối Fanpage + token Graph API. "
                 "Đặt 2 biến INSTAGRAM_USER_ID và INSTAGRAM_ACCESS_TOKEN trong Railway Variables.",
    },
    "zalo": {
        "label": "Zalo",
        "env": [],
        "guide": "Zalo chưa có API đăng bài chính thức cho tài khoản cá nhân. "
                 "Cần đăng nhập Zalo Web bằng mã QR để đăng tay; tool không giả đăng tự động.",
    },
}


class PublishError(Exception):
    pass


def _env(name):
    return (os.environ.get(name) or "").strip()


def connection_status():
    out = []
    for key, cfg in PLATFORMS.items():
        if key == "zalo":
            out.append({"id": key, "label": cfg["label"], "connected": False,
                        "status": "Chưa kết nối chính thức", "guide": cfg["guide"],
                        "env": []})
            continue
        missing = [n for n in cfg["env"] if not _env(n)]
        out.append({"id": key, "label": cfg["label"],
                    "connected": not missing,
                    "status": "Đã kết nối" if not missing else "Chưa kết nối",
                    "guide": cfg["guide"], "env": cfg["env"],
                    "missing_env": missing})
    return out


def is_connected(platform):
    return any(p["id"] == platform and p["connected"]
               for p in connection_status())


def _http(method, url, data=None, headers=None, timeout=120):
    req = urllib.request.Request(url, data=data, method=method,
                                 headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            return r.status, dict(r.headers), body
    except urllib.error.HTTPError as e:
        body = e.read() if e.fp else b""
        raise PublishError(f"{method} {urllib.parse.urlparse(url).netloc} "
                           f"trả {e.code}: {body[:400].decode('utf-8', 'ignore')}")


def _json_body(body):
    try:
        return json.loads(body.decode("utf-8", "ignore") or "{}")
    except Exception:
        return {}


def _caption(post, platform):
    ov = (post.get("overrides") or {}).get(platform) or {}
    parts = [ov.get("caption") or post.get("caption") or ""]
    tags = ov.get("hashtags") or post.get("hashtags") or ""
    if tags:
        parts.append(tags)
    return "\n".join(p.strip() for p in parts if p and p.strip()).strip()


def _title(post, platform):
    ov = (post.get("overrides") or {}).get(platform) or {}
    return (ov.get("title") or post.get("title") or "Video").strip()[:100]


def _privacy(post, platform, default="public"):
    ov = (post.get("overrides") or {}).get(platform) or {}
    v = (ov.get("privacy") or post.get("privacy") or default).lower()
    return v if v in ("public", "unlisted", "private") else default


def _multipart(fields, file_field, path):
    boundary = "----duynguyen" + uuid.uuid4().hex
    chunks = []
    for k, v in fields.items():
        chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; "
                      f"name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    mime = mimetypes.guess_type(path.name)[0] or "video/mp4"
    chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; "
                  f"name=\"{file_field}\"; filename=\"{path.name}\"\r\n"
                  f"Content-Type: {mime}\r\n\r\n".encode())
    chunks.append(Path(path).read_bytes())
    chunks.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


# ---- Facebook Page Reels (video_reels 3 pha) / video thường ----
def post_facebook(post, path):
    page, token = _env("FACEBOOK_PAGE_ID"), _env("FACEBOOK_PAGE_ACCESS_TOKEN")
    if not page or not token:
        raise PublishError("Chưa kết nối Facebook.")
    if post.get("format", "reels") != "reels":
        fields = {"access_token": token, "title": _title(post, "facebook"),
                  "description": _caption(post, "facebook"),
                  "published": "false" if _privacy(post, "facebook") == "private" else "true"}
        data, ctype = _multipart(fields, "source", path)
        _, _, body = _http("POST", f"https://graph.facebook.com/v21.0/{page}/videos",
                           data, {"Content-Type": ctype}, timeout=600)
        vid = _json_body(body).get("id")
        if not vid:
            raise PublishError("Facebook không xác nhận video: "
                               + str(_json_body(body))[:300])
        return f"https://www.facebook.com/{page}/videos/{vid}"
    # Reels: start -> upload rupload -> finish publish. Chỉ Fanpage,
    # API không cho đăng Reels lên trang cá nhân.
    form = urllib.parse.urlencode({"upload_phase": "start",
                                   "access_token": token}).encode()
    _, _, body = _http("POST",
                       f"https://graph.facebook.com/v21.0/{page}/video_reels",
                       form, {"Content-Type": "application/x-www-form-urlencoded"})
    d = _json_body(body)
    video_id, upload_url = d.get("video_id"), d.get("upload_url")
    if not video_id or not upload_url:
        raise PublishError("Facebook không mở phiên đăng Reels (cần Fanpage + "
                           "token quyền đăng video): " + str(d)[:300])
    size = Path(path).stat().st_size
    _http("POST", upload_url, Path(path).read_bytes(),
          {"Authorization": f"OAuth {token}", "offset": "0",
           "file_size": str(size)}, timeout=1200)
    state = "DRAFT" if _privacy(post, "facebook") == "private" else "PUBLISHED"
    form = urllib.parse.urlencode({
        "upload_phase": "finish", "video_id": video_id,
        "video_state": state, "title": _title(post, "facebook"),
        "description": _caption(post, "facebook"),
        "access_token": token}).encode()
    _, _, body = _http("POST",
                       f"https://graph.facebook.com/v21.0/{page}/video_reels",
                       form, {"Content-Type": "application/x-www-form-urlencoded"})
    d = _json_body(body)
    if not (d.get("success") or d.get("video_id") or d.get("id")):
        raise PublishError("Facebook không xác nhận đăng Reels: " + str(d)[:300])
    return f"https://www.facebook.com/reel/{video_id}"


# ---- YouTube (OAuth refresh + resumable upload) ----
def post_youtube(post, path):
    cid, secret, refresh = (_env("YOUTUBE_CLIENT_ID"),
                            _env("YOUTUBE_CLIENT_SECRET"),
                            _env("YOUTUBE_REFRESH_TOKEN"))
    if not (cid and secret and refresh):
        raise PublishError("Chưa kết nối YouTube.")
    form = urllib.parse.urlencode({
        "client_id": cid, "client_secret": secret,
        "refresh_token": refresh, "grant_type": "refresh_token"}).encode()
    _, _, body = _http("POST", "https://oauth2.googleapis.com/token", form,
                       {"Content-Type": "application/x-www-form-urlencoded"})
    token = _json_body(body).get("access_token")
    if not token:
        raise PublishError("YouTube không cấp access token (refresh token hết hạn?).")
    desc = _caption(post, "youtube")
    if post.get("format", "reels") == "reels" and "#shorts" not in desc.lower():
        desc = (desc + "\n#Shorts").strip()
    meta = {"snippet": {"title": _title(post, "youtube"),
                        "description": desc,
                        "categoryId": "22"},
            "status": {"privacyStatus": _privacy(post, "youtube"),
                       "selfDeclaredMadeForKids": False}}
    size = Path(path).stat().st_size
    _, headers, _ = _http(
        "POST",
        "https://www.googleapis.com/upload/youtube/v3/videos"
        "?uploadType=resumable&part=snippet,status",
        json.dumps(meta).encode(),
        {"Authorization": f"Bearer {token}",
         "Content-Type": "application/json; charset=UTF-8",
         "X-Upload-Content-Length": str(size),
         "X-Upload-Content-Type": "video/mp4"})
    session = headers.get("Location") or headers.get("location")
    if not session:
        raise PublishError("YouTube không mở phiên tải lên.")
    _, _, body = _http("PUT", session, Path(path).read_bytes(),
                       {"Content-Type": "video/mp4"}, timeout=1800)
    vid = _json_body(body).get("id")
    if not vid:
        raise PublishError("YouTube không xác nhận video: "
                           + body[:300].decode("utf-8", "ignore"))
    return f"https://www.youtube.com/watch?v={vid}"


# ---- TikTok Content Posting API (FILE_UPLOAD) ----
def post_tiktok(post, path):
    token = _env("TIKTOK_ACCESS_TOKEN")
    if not token:
        raise PublishError("Chưa kết nối TikTok.")
    size = Path(path).stat().st_size
    chunk = min(size, 10 * 1024 * 1024)
    total_chunks = max(1, (size + chunk - 1) // chunk)
    privacy = {"public": "PUBLIC_TO_EVERYONE", "unlisted": "MUTUAL_FOLLOW_FRIENDS",
               "private": "SELF_ONLY"}[_privacy(post, "tiktok")]
    payload = {"post_info": {"title": (_caption(post, "tiktok")
                                       or _title(post, "tiktok"))[:2200],
                             "privacy_level": privacy,
                             "disable_duet": False, "disable_comment": False,
                             "disable_stitch": False},
               "source_info": {"source": "FILE_UPLOAD", "video_size": size,
                               "chunk_size": chunk,
                               "total_chunk_count": total_chunks}}
    _, _, body = _http(
        "POST",
        "https://open.tiktokapis.com/v2/post/publish/video/init/",
        json.dumps(payload).encode(),
        {"Authorization": f"Bearer {token}",
         "Content-Type": "application/json; charset=UTF-8"})
    d = (_json_body(body).get("data") or {})
    upload_url, publish_id = d.get("upload_url"), d.get("publish_id")
    if not upload_url or not publish_id:
        raise PublishError("TikTok không mở phiên đăng: " + str(_json_body(body))[:300])
    data = Path(path).read_bytes()
    for i in range(total_chunks):
        part = data[i * chunk:(i + 1) * chunk]
        start, end = i * chunk, i * chunk + len(part) - 1
        _http("PUT", upload_url, part,
              {"Content-Type": "video/mp4",
               "Content-Range": f"bytes {start}-{end}/{size}",
               "Content-Length": str(len(part))}, timeout=600)
    # Chờ TikTok xác nhận; chưa xác nhận thì báo lỗi thật, không giả xong.
    for _ in range(30):
        time.sleep(4)
        _, _, body = _http(
            "POST",
            "https://open.tiktokapis.com/v2/post/publish/status/fetch/",
            json.dumps({"publish_id": publish_id}).encode(),
            {"Authorization": f"Bearer {token}",
             "Content-Type": "application/json; charset=UTF-8"})
        st = ((_json_body(body).get("data") or {}).get("status") or "")
        if st == "PUBLISH_COMPLETE":
            ids = ((_json_body(body).get("data") or {})
                   .get("publicaly_available_post_id") or [])
            return (f"https://www.tiktok.com/video/{ids[0]}" if ids
                    else "https://www.tiktok.com/profile")
        if st in ("FAILED", "PUBLISH_FAILED"):
            raise PublishError("TikTok báo đăng thất bại: "
                               + str(_json_body(body))[:300])
    raise PublishError("TikTok chưa xác nhận đăng xong sau 2 phút "
                       f"(publish_id {publish_id}); kiểm tra lại trong app TikTok.")


# ---- Instagram Reels (Graph API resumable container) ----
def post_instagram(post, path):
    uid, token = _env("INSTAGRAM_USER_ID"), _env("INSTAGRAM_ACCESS_TOKEN")
    if not uid or not token:
        raise PublishError("Chưa kết nối Instagram.")
    form = urllib.parse.urlencode({
        "media_type": "REELS", "upload_type": "resumable",
        "caption": _caption(post, "instagram"),
        "access_token": token}).encode()
    _, _, body = _http("POST", f"https://graph.facebook.com/v21.0/{uid}/media",
                       form, {"Content-Type": "application/x-www-form-urlencoded"})
    d = _json_body(body)
    container, uri = d.get("id"), d.get("uri")
    if not container or not uri:
        raise PublishError("Instagram không tạo được container: " + str(d)[:300])
    size = Path(path).stat().st_size
    _http("POST", uri, Path(path).read_bytes(),
          {"Authorization": f"OAuth {token}", "offset": "0",
           "file_size": str(size)}, timeout=1200)
    for _ in range(30):
        time.sleep(4)
        q = urllib.parse.urlencode({"fields": "status_code",
                                    "access_token": token})
        _, _, body = _http("GET",
                           f"https://graph.facebook.com/v21.0/{container}?{q}")
        code = _json_body(body).get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise PublishError(f"Instagram xử lý video lỗi ({code}).")
    else:
        raise PublishError("Instagram chưa xử lý xong video sau 2 phút.")
    form = urllib.parse.urlencode({"creation_id": container,
                                   "access_token": token}).encode()
    _, _, body = _http("POST",
                       f"https://graph.facebook.com/v21.0/{uid}/media_publish",
                       form, {"Content-Type": "application/x-www-form-urlencoded"})
    mid = _json_body(body).get("id")
    if not mid:
        raise PublishError("Instagram không xác nhận đăng: "
                           + str(_json_body(body))[:300])
    q = urllib.parse.urlencode({"fields": "permalink", "access_token": token})
    try:
        _, _, body = _http("GET", f"https://graph.facebook.com/v21.0/{mid}?{q}")
        return _json_body(body).get("permalink") or "https://www.instagram.com/"
    except PublishError:
        return "https://www.instagram.com/"


def post_zalo(post, path):
    raise PublishError("Chưa kết nối chính thức Zalo: Zalo không có API đăng bài "
                       "cho tài khoản cá nhân, cần đăng nhập Zalo Web bằng mã QR "
                       "để đăng tay.")


ADAPTERS = {"facebook": post_facebook, "tiktok": post_tiktok,
            "youtube": post_youtube, "instagram": post_instagram,
            "zalo": post_zalo}


# ---- Đăng ảnh ----
def post_facebook_photo(post, paths):
    page, token = _env("FACEBOOK_PAGE_ID"), _env("FACEBOOK_PAGE_ACCESS_TOKEN")
    if not page or not token:
        raise PublishError("Chưa kết nối Facebook.")
    if len(paths) == 1:
        data, ctype = _multipart(
            {"access_token": token, "caption": _caption(post, "facebook"),
             "published": "false" if _privacy(post, "facebook") == "private" else "true"},
            "source", paths[0])
        _, _, body = _http("POST", f"https://graph.facebook.com/v21.0/{page}/photos",
                           data, {"Content-Type": ctype}, timeout=300)
        d = _json_body(body)
        pid = d.get("post_id") or d.get("id")
        if not pid:
            raise PublishError("Facebook không xác nhận ảnh: " + str(d)[:300])
        return f"https://www.facebook.com/{pid}"
    media_ids = []
    for path in paths:
        data, ctype = _multipart({"access_token": token, "published": "false"},
                                 "source", path)
        _, _, body = _http("POST", f"https://graph.facebook.com/v21.0/{page}/photos",
                           data, {"Content-Type": ctype}, timeout=300)
        mid = _json_body(body).get("id")
        if not mid:
            raise PublishError("Facebook không nhận một ảnh trong bộ: "
                               + str(_json_body(body))[:300])
        media_ids.append(mid)
    form = {"message": _caption(post, "facebook"), "access_token": token}
    for i, mid in enumerate(media_ids):
        form[f"attached_media[{i}]"] = json.dumps({"media_fbid": mid})
    _, _, body = _http("POST", f"https://graph.facebook.com/v21.0/{page}/feed",
                       urllib.parse.urlencode(form).encode(),
                       {"Content-Type": "application/x-www-form-urlencoded"})
    pid = _json_body(body).get("id")
    if not pid:
        raise PublishError("Facebook không xác nhận bài nhiều ảnh: "
                           + str(_json_body(body))[:300])
    return f"https://www.facebook.com/{pid}"


def _ig_wait_container(container, token):
    for _ in range(30):
        time.sleep(3)
        q = urllib.parse.urlencode({"fields": "status_code",
                                    "access_token": token})
        _, _, body = _http("GET",
                           f"https://graph.facebook.com/v21.0/{container}?{q}")
        code = _json_body(body).get("status_code")
        if code == "FINISHED":
            return
        if code in ("ERROR", "EXPIRED"):
            raise PublishError(f"Instagram xử lý ảnh lỗi ({code}).")
    raise PublishError("Instagram chưa xử lý xong ảnh.")


def post_instagram_photo(post, paths, public_urls):
    uid, token = _env("INSTAGRAM_USER_ID"), _env("INSTAGRAM_ACCESS_TOKEN")
    if not uid or not token:
        raise PublishError("Chưa kết nối Instagram.")
    if not public_urls or len(public_urls) != len(paths):
        raise PublishError("Instagram đăng ảnh cần link ảnh công khai: đặt biến "
                           "PUBLIC_BASE_URL là địa chỉ tool trên Railway.")
    story = post.get("format") == "story"
    def container(fields):
        form = urllib.parse.urlencode({**fields, "access_token": token}).encode()
        _, _, body = _http("POST", f"https://graph.facebook.com/v21.0/{uid}/media",
                           form, {"Content-Type": "application/x-www-form-urlencoded"})
        cid = _json_body(body).get("id")
        if not cid:
            raise PublishError("Instagram không tạo được container ảnh: "
                               + str(_json_body(body))[:300])
        return cid
    if story:
        cid = container({"media_type": "STORIES", "image_url": public_urls[0]})
    elif len(paths) == 1:
        cid = container({"image_url": public_urls[0],
                         "caption": _caption(post, "instagram")})
    else:
        children = [container({"image_url": u, "is_carousel_item": "true"})
                    for u in public_urls]
        for c in children:
            _ig_wait_container(c, token)
        cid = container({"media_type": "CAROUSEL",
                         "children": ",".join(children),
                         "caption": _caption(post, "instagram")})
    _ig_wait_container(cid, token)
    form = urllib.parse.urlencode({"creation_id": cid,
                                   "access_token": token}).encode()
    _, _, body = _http("POST",
                       f"https://graph.facebook.com/v21.0/{uid}/media_publish",
                       form, {"Content-Type": "application/x-www-form-urlencoded"})
    mid = _json_body(body).get("id")
    if not mid:
        raise PublishError("Instagram không xác nhận đăng ảnh: "
                           + str(_json_body(body))[:300])
    q = urllib.parse.urlencode({"fields": "permalink", "access_token": token})
    try:
        _, _, body = _http("GET", f"https://graph.facebook.com/v21.0/{mid}?{q}")
        return _json_body(body).get("permalink") or "https://www.instagram.com/"
    except PublishError:
        return "https://www.instagram.com/"


def post_tiktok_photo(post, paths, public_urls):
    token = _env("TIKTOK_ACCESS_TOKEN")
    if not token:
        raise PublishError("Chưa kết nối TikTok.")
    if not public_urls:
        raise PublishError("TikTok đăng ảnh (photo mode) cần link ảnh công khai "
                           "trên tên miền đã xác minh với TikTok: đặt PUBLIC_BASE_URL "
                           "và xác minh tên miền trong TikTok app, chưa có thì tool "
                           "không đăng ảnh TikTok được.")
    privacy = {"public": "PUBLIC_TO_EVERYONE", "unlisted": "MUTUAL_FOLLOW_FRIENDS",
               "private": "SELF_ONLY"}[_privacy(post, "tiktok")]
    payload = {"post_info": {"title": _title(post, "tiktok"),
                             "description": _caption(post, "tiktok")[:4000],
                             "privacy_level": privacy, "disable_comment": False,
                             "auto_add_music": True},
               "source_info": {"source": "PULL_FROM_URL",
                               "photo_cover_index": 0,
                               "photo_images": public_urls},
               "post_mode": "DIRECT_POST", "media_type": "PHOTO"}
    _, _, body = _http("POST",
                       "https://open.tiktokapis.com/v2/post/publish/content/init/",
                       json.dumps(payload).encode(),
                       {"Authorization": f"Bearer {token}",
                        "Content-Type": "application/json; charset=UTF-8"})
    d = (_json_body(body).get("data") or {})
    publish_id = d.get("publish_id")
    if not publish_id:
        raise PublishError("TikTok không mở phiên đăng ảnh: "
                           + str(_json_body(body))[:300])
    for _ in range(30):
        time.sleep(4)
        _, _, body = _http(
            "POST", "https://open.tiktokapis.com/v2/post/publish/status/fetch/",
            json.dumps({"publish_id": publish_id}).encode(),
            {"Authorization": f"Bearer {token}",
             "Content-Type": "application/json; charset=UTF-8"})
        data = _json_body(body).get("data") or {}
        if data.get("status") == "PUBLISH_COMPLETE":
            ids = data.get("publicaly_available_post_id") or []
            return (f"https://www.tiktok.com/photo/{ids[0]}" if ids
                    else "https://www.tiktok.com/profile")
        if data.get("status") in ("FAILED", "PUBLISH_FAILED"):
            raise PublishError("TikTok báo đăng ảnh thất bại: "
                               + str(_json_body(body))[:300])
    raise PublishError("TikTok chưa xác nhận đăng ảnh sau 2 phút.")


def publish_photo(platform, post, paths, public_urls=None):
    if platform == "youtube":
        raise PublishError("YouTube không hỗ trợ đăng ảnh qua tool, chỉ đăng "
                           "video/Shorts.")
    if platform != "zalo" and not is_connected(platform):
        raise PublishError(f"Chưa kết nối {PLATFORMS[platform]['label']}.")
    if platform == "facebook":
        return post_facebook_photo(post, paths)
    if platform == "instagram":
        return post_instagram_photo(post, paths, public_urls or [])
    if platform == "tiktok":
        return post_tiktok_photo(post, paths, public_urls or [])
    if platform == "youtube":
        raise PublishError("YouTube không hỗ trợ đăng ảnh qua tool, chỉ đăng "
                           "video/Shorts.")
    if platform == "zalo":
        raise PublishError("Chưa kết nối chính thức Zalo: cần đăng nhập Zalo Web "
                           "bằng mã QR để đăng ảnh tay.")
    raise PublishError(f"Nền tảng không hỗ trợ: {platform}")


def publish(platform, post, path):
    """Đăng 1 nền tảng. Trả URL bài đăng khi nền tảng xác nhận thật."""
    if platform not in ADAPTERS:
        raise PublishError(f"Nền tảng không hỗ trợ: {platform}")
    if platform != "zalo" and not is_connected(platform):
        raise PublishError(f"Chưa kết nối {PLATFORMS[platform]['label']}.")
    return ADAPTERS[platform](post, Path(path))
