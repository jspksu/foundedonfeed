#!/usr/bin/env python3
"""Found on Feed drafts tool. Sends slide posts to the @foundedonfeed TikTok INBOX AS DRAFTS ONLY.

It never publishes: every upload uses post_mode MEDIA_UPLOAD (the creator's inbox), and the
script refuses to run if that ever changes. Secrets live outside this repo, in $FOF_HOME if set, else
  %USERPROFILE%\\.foundedonfeed\\secrets.json   {"client_key": "...", "client_secret": "..."}
  %USERPROFILE%\\.foundedonfeed\\tokens.json    (written by `auth`)

Commands
  python fof_drafts.py auth-url                 print the TikTok sign-in link
  python fof_drafts.py auth CODE                exchange the code shown on callback.html for tokens
  python fof_drafts.py stats OUT.json           write account + per-video stats (real numbers, timestamped)
  python fof_drafts.py prepare POST_DIR ID      convert slides to JPG and copy them into the site repo (slides/ID/)
  python fof_drafts.py upload ID                git add/commit/push slides/ID/ in the site repo
  python fof_drafts.py send POST_DIR ID         send the post as an inbox draft (slides must already be live on the site)
  python fof_drafts.py status PUBLISH_ID        check an upload's status
Standard library only, plus Pillow for `prepare` if slides are not JPG already.
"""
import json, os, sys, time, secrets as _sec, subprocess, urllib.request, urllib.parse, urllib.error, glob, shutil, datetime

SITE = "https://jspksu.github.io/foundedonfeed"
REDIRECT = SITE + "/callback.html"
SCOPES = "user.info.basic,user.info.profile,user.info.stats,video.list,video.upload,video.publish"
API = "https://open.tiktokapis.com"
# Where secrets.json/tokens.json live. Cloud runs set FOF_HOME to the project's private folder.
HOME = os.environ.get("FOF_HOME") or os.path.join(os.path.expanduser("~"), ".foundedonfeed")
REPO = os.environ.get("FOF_SITE_REPO", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
POST_MODE = "MEDIA_UPLOAD"  # inbox draft. NEVER change to DIRECT_POST.

def _load(name):
    p = os.path.join(HOME, name)
    if not os.path.exists(p):
        sys.exit(f"Missing {p}. See the header of this script.")
    return json.load(open(p, encoding="utf-8"))

def _save(name, data):
    os.makedirs(HOME, exist_ok=True)
    p = os.path.join(HOME, name)
    json.dump(data, open(p, "w", encoding="utf-8"), indent=1)
    try: os.chmod(p, 0o600)
    except OSError: pass

def _req(method, url, data=None, headers=None, form=False):
    h = dict(headers or {})
    body = None
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode(); h["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            body = json.dumps(data).encode(); h["Content-Type"] = "application/json; charset=UTF-8"
    r = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            return json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return {"http_error": e.code, "body": e.read().decode(errors="replace")[:2000]}

def auth_url():
    s = _load("secrets.json"); state = _sec.token_urlsafe(16)
    _save("state.json", {"state": state})
    q = urllib.parse.urlencode({"client_key": s["client_key"], "scope": SCOPES, "response_type": "code",
                                "redirect_uri": REDIRECT, "state": state})
    print("https://www.tiktok.com/v2/auth/authorize/?" + q)

def auth(code):
    s = _load("secrets.json")
    t = _req("POST", API + "/v2/oauth/token/", {"client_key": s["client_key"], "client_secret": s["client_secret"],
             "code": code, "grant_type": "authorization_code", "redirect_uri": REDIRECT}, form=True)
    if "access_token" not in t: sys.exit("Sign-in failed: " + json.dumps(t)[:800])
    t["obtained_at"] = int(time.time()); _save("tokens.json", t)
    print("Signed in. Scopes:", t.get("scope"), "| open_id saved. Tokens are in", HOME)

def token():
    t = _load("tokens.json")
    if time.time() < t["obtained_at"] + int(t.get("expires_in", 0)) - 300:
        return t["access_token"]
    s = _load("secrets.json")
    n = _req("POST", API + "/v2/oauth/token/", {"client_key": s["client_key"], "client_secret": s["client_secret"],
             "grant_type": "refresh_token", "refresh_token": t["refresh_token"]}, form=True)
    if "access_token" not in n: sys.exit("Token refresh failed, run auth-url and auth again: " + json.dumps(n)[:600])
    n["obtained_at"] = int(time.time()); _save("tokens.json", n)
    return n["access_token"]

def stats(out):
    a = {"Authorization": "Bearer " + token()}
    u = _req("GET", API + "/v2/user/info/?fields=open_id,display_name,username,follower_count,following_count,likes_count,video_count", headers=a)
    vids, cursor = [], None
    for _ in range(10):
        body = {"max_count": 20}
        if cursor: body["cursor"] = cursor
        v = _req("POST", API + "/v2/video/list/?fields=id,title,video_description,create_time,view_count,like_count,comment_count,share_count", body, headers=a)
        d = v.get("data") or {}
        vids += d.get("videos") or []
        if not d.get("has_more"): break
        cursor = d.get("cursor")
    res = {"pulled_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "source": "TikTok API (user.info.stats, video.list)", "user": u.get("data", {}).get("user", u), "videos": vids,
           "errors": [x for x in (u.get("error"), ) if x and x.get("code") != "ok"]}
    json.dump(res, open(out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(f"Wrote {out}: {len(vids)} videos, followers {res['user'].get('follower_count', 'unknown')}")

def slides_of(post_dir):
    fs = sorted(glob.glob(os.path.join(post_dir, "Final slides", "*.*")))
    fs = [f for f in fs if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))]
    if not fs: sys.exit("No slides in " + post_dir)
    return fs

def prepare(post_dir, pid):
    dst = os.path.join(REPO, "slides", pid); os.makedirs(dst, exist_ok=True)
    for i, f in enumerate(slides_of(post_dir), 1):
        out = os.path.join(dst, f"{i:02d}.jpg")
        if f.lower().endswith((".jpg", ".jpeg")): shutil.copyfile(f, out)
        else:
            from PIL import Image
            Image.open(f).convert("RGB").save(out, quality=92)
    print("Prepared", len(os.listdir(dst)), "JPGs in", dst)

def upload(pid):
    for c in (["git", "-C", REPO, "add", f"slides/{pid}"], ["git", "-C", REPO, "commit", "-m", f"Slides for {pid}"],
              ["git", "-C", REPO, "push"]):
        subprocess.run(c, check=c[3] != "commit")
    print("Pushed. GitHub Pages usually serves them within a minute.")

def caption_of(post_dir):
    p = os.path.join(post_dir, "CAPTION.md")
    lines = [l for l in open(p, encoding="utf-8").read().splitlines()
             if not l.startswith("Publishing note") and not l.startswith("# ")]
    return "\n".join(lines).strip()

def send(post_dir, pid):
    assert POST_MODE == "MEDIA_UPLOAD", "Refusing: this tool only sends inbox drafts."
    n = len(slides_of(post_dir))
    urls = [f"{SITE}/slides/{pid}/{i:02d}.jpg" for i in range(1, n + 1)]
    for u in urls:
        try: urllib.request.urlopen(urllib.request.Request(u, method="HEAD"), timeout=30)
        except Exception as e: sys.exit(f"Slide not live yet: {u} ({e}). Run upload and wait a minute.")
    cap = caption_of(post_dir)
    body = {"post_info": {"title": cap.split("\n")[0][:90], "description": cap[:4000]},
            "source_info": {"source": "PULL_FROM_URL", "photo_cover_index": 0, "photo_images": urls},
            "post_mode": POST_MODE, "media_type": "PHOTO"}
    r = _req("POST", API + "/v2/post/publish/content/init/", body, headers={"Authorization": "Bearer " + token()})
    print(json.dumps(r, indent=1))
    if (r.get("error") or {}).get("code") != "ok": sys.exit(1)
    print("Sent to the TikTok inbox as a draft. Open TikTok, add the sound, and post by hand.")

def status(publish_id):
    print(json.dumps(_req("POST", API + "/v2/post/publish/status/fetch/", {"publish_id": publish_id},
                          headers={"Authorization": "Bearer " + token()}), indent=1))

if __name__ == "__main__":
    a = sys.argv[1:]
    cmds = {"auth-url": (auth_url, 0), "auth": (auth, 1), "stats": (stats, 1), "prepare": (prepare, 2),
            "upload": (upload, 1), "send": (send, 2), "status": (status, 1)}
    if not a or a[0] not in cmds or len(a) - 1 != cmds[a[0]][1]: sys.exit(__doc__)
    cmds[a[0]][0](*a[1:])
