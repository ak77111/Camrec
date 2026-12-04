import os
import re
import signal
import subprocess
import time
from pathlib import Path
from playwright.sync_api import sync_playwright
from playwright_stealth import stealth_sync

SITE_URL = os.environ.get("SITE_URL", "https://camcloudrecorder.com").rstrip("/")
CCR_EMAIL = os.environ.get("CCR_EMAIL", "").strip()
CCR_PASSWORD = os.environ.get("CCR_PASSWORD", "").strip()
STREAM_NAME = os.environ.get("STREAM_NAME", "").strip()

DOWNLOAD_DIR = Path("downloads")
DOWNLOAD_DIR.mkdir(exist_ok=True)
COOKIES_FILE = Path("cookies.txt")


def stop_screen_recording():
    pid_file = Path("rec.pid")
    if pid_file.exists():
        try:
            pid = int(pid_file.read_text().strip())
            os.kill(pid, signal.SIGINT)
            time.sleep(2)
            print("Screen recording safely stop ho gayi.")
        except ProcessLookupError:
            pass
        except Exception as e:
            print(f"Recording stop warning: {e}")


def export_netscape_cookies(context, filepath: Path):
    cookies = context.cookies()
    lines = ["# Netscape HTTP Cookie File\n"]
    for c in cookies:
        domain = c.get("domain", "")
        include_sub = "TRUE" if domain.startswith(".") else "FALSE"
        path = c.get("path", "/")
        secure = "TRUE" if c.get("secure", False) else "FALSE"
        expires = str(int(c.get("expires", 0))) if c.get("expires", -1) > 0 else "0"
        name = c.get("name", "")
        value = c.get("value", "")
        lines.append(f"{domain}\t{include_sub}\t{path}\t{secure}\t{expires}\t{name}\t{value}\n")
    filepath.write_text("".join(lines), encoding="utf-8")


def dismiss_popups(page):
    button_patterns = [
        r"accept all", r"accept", r"i agree", r"agree", r"continue",
        r"enter", r"i am 18", r"18\+", r"yes, i am", r"confirm", r"got it", r"ok"
    ]
    for pat in button_patterns:
        try:
            loc = page.locator("button:visible, a:visible, input[type='button']:visible, input[type='submit']:visible").filter(
                has_text=re.compile(pat, re.IGNORECASE)
            )
            if loc.count() > 0 and loc.first.is_visible(timeout=600):
                loc.first.click(timeout=1500)
                time.sleep(0.8)
        except Exception:
            continue


def wait_for_page_ready(page, max_wait=30):
    """Agar page par koi temporary security check/loading screen ho toh clear hone ka wait kare."""
    start = time.time()
    while time.time() - start < max_wait:
        title = page.title().lower()
        if any(k in title for k in ["just a moment", "checking your browser"]):
            print("Page load/check chal raha hai, wait kar rahe hain...")
            time.sleep(3)
        else:
            return


def try_open_streams_menu(page):
    menu_selectors = [
        "button[aria-label*='menu' i]:visible",
        "button[class*='hamburger' i]:visible",
        "button[class*='menu' i]:visible",
        ".navbar-toggler:visible",
        "header button:has(svg):visible",
        "nav button:has(svg):visible",
        "[class*='menu-icon' i]:visible",
    ]
    for sel in menu_selectors:
        try:
            el = page.locator(sel).last
            if el.is_visible(timeout=1200):
                el.click()
                print(f"3-line menu click hua: {sel}")
                time.sleep(1.5)
                break
        except Exception:
            continue

    stream_link = page.locator("a:visible, button:visible, li:visible, span:visible").filter(
        has_text=re.compile(r"^\s*streams?\s*$", re.IGNORECASE)
    )
    if stream_link.count() > 0:
        try:
            stream_link.first.click(timeout=3000)
            print("Streams section par click kiya.")
            time.sleep(3)
        except Exception:
            pass


def find_and_click_stream(page, target_name: str, max_scrolls=25) -> bool:
    pattern = re.compile(re.escape(target_name), re.IGNORECASE)

    for i in range(max_scrolls):
        link_loc = page.locator("a:visible").filter(has_text=pattern)
        if link_loc.count() > 0:
            el = link_loc.first
            try:
                el.scroll_into_view_if_needed()
                time.sleep(0.5)
                print(f"Direct link mila (scroll {i}): {target_name}")
                el.click(force=True)
                time.sleep(3)
                return True
            except Exception:
                pass

        text_loc = page.get_by_text(pattern).locator("visible=true")
        count = text_loc.count()
        for idx in range(count):
            el = text_loc.nth(idx)
            try:
                el.scroll_into_view_if_needed()
                time.sleep(0.5)
                box = el.bounding_box()
                if box and box["width"] > 0 and box["height"] > 0:
                    print(f"Text element mila (scroll {i}), click kar rahe hain: {target_name}")
                    try:
                        el.click(force=True, timeout=2000)
                    except Exception:
                        cx = box["x"] + box["width"] / 2
                        cy = box["y"] + box["height"] / 2
                        page.mouse.click(cx, cy)
                    time.sleep(3)
                    return True
            except Exception:
                continue

        print(f"'{target_name}' abhi screen par nahi dikha, scroll {i + 1}/{max_scrolls}...")
        page.mouse.wheel(0, 1000)
        time.sleep(1.5)

    return False


def click_top_thumbnail(page, context):
    """Model page par sabse upar wali video ke thumbnail par click kare aur player page par jaye."""
    time.sleep(2)
    url_before = page.url
    pages_before = len(context.pages)

    candidate = page.evaluate("""() => {
        const items = [];
        const nodes = document.querySelectorAll('img, video, [class*="thumb" i], [class*="poster" i], [class*="preview" i], [style*="background-image"]');

        for (const el of nodes) {
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            if (style.visibility === 'hidden' || style.display === 'none' || parseFloat(style.opacity) === 0) continue;

            if (rect.width < 120 || rect.height < 65) continue;
            if (rect.top < 75) continue;
            if (el.closest('header, nav')) continue;

            const isRoundAvatar = style.borderRadius.includes('50%') || style.borderRadius.includes('9999');
            if (isRoundAvatar && rect.width < 220) continue;

            items.push({
                x: rect.left + rect.width / 2,
                y: rect.top + rect.height / 2,
                top: rect.top,
                left: rect.left,
                width: rect.width,
                height: rect.height,
                tag: el.tagName
            });
        }

        items.sort((a, b) => (a.top - b.top) || (a.left - b.left));
        return items.length > 0 ? items[0] : null;
    }""")

    if candidate:
        print(
            f"Top thumbnail mila ({candidate['tag']} {int(candidate['width'])}x{int(candidate['height'])} "
            f"at x={int(candidate['x'])}, y={int(candidate['y'])}), click kar rahe hain..."
        )
        if candidate["y"] > 650:
            page.mouse.wheel(0, int(candidate["y"] - 300))
            time.sleep(1)
            return click_top_thumbnail(page, context)

        page.mouse.move(candidate["x"], candidate["y"])
        time.sleep(0.3)
        page.mouse.click(candidate["x"], candidate["y"])
        time.sleep(4)
    else:
        print("Visual thumbnail nahi mila, fallback recording links check kar rahe hain...")
        fallback_selectors = [
            "a[href*='video' i]:visible",
            "a[href*='watch' i]:visible",
            "a[href*='play' i]:visible",
            "a[href*='recording' i]:visible",
            "table tbody tr:first-child a:visible",
            "table tbody tr:first-child:visible",
        ]
        for sel in fallback_selectors:
            loc = page.locator(sel)
            if loc.count() > 0:
                try:
                    loc.first.scroll_into_view_if_needed()
                    loc.first.click(force=True)
                    print(f"Fallback selector click hua: {sel}")
                    time.sleep(4)
                    break
                except Exception:
                    continue

    if len(context.pages) > pages_before:
        new_page = context.pages[-1]
        new_page.wait_for_load_state("domcontentloaded", timeout=15000)
        print(f"Naya tab khula: {new_page.url}")
        return new_page

    if page.url != url_before:
        print(f"Video player page par pahunch gaye: {page.url}")
    else:
        print(f"URL same hai ({page.url}), ho sakta hai player modal/inline khula ho.")

    return page


def trigger_video_play(page, captured_urls):
    """Video page par play button ya video player par click karke playback start kare."""
    dismiss_popups(page)

    play_selectors = [
        "button[aria-label*='play' i]:visible",
        ".vjs-big-play-button:visible",
        ".plyr__control--overlaid:visible",
        ".jw-display-icon-container:visible",
        "[class*='play-btn' i]:visible",
        "[class*='play-button' i]:visible",
        "button:visible:has-text('Play')",
        "a:visible:has-text('Play')",
        "video:visible",
    ]

    for frame in [page] + [f for f in page.frames if f != page.main_frame]:
        if captured_urls:
            return
        for sel in play_selectors:
            if captured_urls:
                return
            try:
                loc = frame.locator(sel).first
                if loc.is_visible(timeout=1500):
                    print(f"Play element mila ({sel}), click kar rahe hain...")
                    loc.scroll_into_view_if_needed()
                    box = loc.bounding_box()
                    try:
                        loc.click(force=True, timeout=2000)
                    except Exception:
                        if box:
                            page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                    time.sleep(4)
            except Exception:
                continue

    if not captured_urls:
        try:
            vbox = page.evaluate("""() => {
                const v = document.querySelector('video');
                if (!v) return null;
                v.muted = true;
                v.play().catch(() => {});
                const r = v.getBoundingClientRect();
                return { x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height };
            }""")
            if vbox and vbox["w"] > 50 and vbox["h"] > 50:
                print("Video element ke center par click karke play trigger kar rahe hain...")
                page.mouse.click(vbox["x"], vbox["y"])
                time.sleep(4)
        except Exception:
            pass


def select_best_media_url(urls):
    """Preview/thumb clips chhod kar asli full recording stream URL chune."""
    filtered = [u for u in urls if not any(bad in u.lower() for bad in ["preview", "thumb", "sprite", "poster"])]
    candidates = filtered if filtered else urls

    # Priority: master m3u8 > any m3u8 > direct mp4
    for u in candidates:
        if "master" in u.lower() and ".m3u8" in u.lower():
            return u
    for u in candidates:
        if ".m3u8" in u.lower():
            return u
    for u in candidates:
        if ".mp4" in u.lower():
            return u
    return candidates[0]


def main():
    print(f"CCR_EMAIL length: {len(CCR_EMAIL)} | CCR_PASSWORD length: {len(CCR_PASSWORD)}")
    if not CCR_EMAIL or not CCR_PASSWORD:
        raise RuntimeError("CCR_EMAIL ya CCR_PASSWORD secret khali hai!")

    captured_urls = []
    user_agent = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/129.0.0.0 Safari/537.36"
    )

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--window-size=1280,720",
            ],
        )
        context = browser.new_context(
            viewport={"width": 1280, "height": 720},
            user_agent=user_agent,
            locale="en-US",
        )

        def handle_response(response):
            url = response.url
            ctype = response.headers.get("content-type", "").lower()
            if any(ext in url.lower() for ext in [".m3u8", ".mpd", ".mp4"]) or "mpegurl" in ctype or "video/" in ctype:
                if "blob:" not in url and url not in captured_urls:
                    print(f"Captured media URL: {url}")
                    captured_urls.append(url)

        def attach_listeners(target_page):
            target_page.on("response", handle_response)

        context.on("page", attach_listeners)
        page = context.new_page()
        attach_listeners(page)
        stealth_sync(page)

        # 1. Website kholein
        print(f"Opening {SITE_URL} ...")
        page.goto(SITE_URL, wait_until="domcontentloaded", timeout=60000)
        time.sleep(3)
        wait_for_page_ready(page)
        dismiss_popups(page)

        # 2. Login karein
        login_trigger = page.locator("a:visible, button:visible").filter(
            has_text=re.compile(r"log\s*in|sign\s*in", re.IGNORECASE)
        )
        if page.locator("input[type='password']:visible").count() == 0 and login_trigger.count() > 0:
            login_trigger.first.click()
            time.sleep(3)
            wait_for_page_ready(page)
            dismiss_popups(page)

        pass_input = page.locator("input[type='password']:visible").first
        pass_input.wait_for(state="visible", timeout=15000)

        email_input = page.locator(
            "input[type='email']:visible, input[name*='email' i]:visible, input[name*='user' i]:visible, input[placeholder*='email' i]:visible, input[placeholder*='user' i]:visible"
        ).first
        if email_input.count() == 0:
            email_input = page.locator("form input[type='text']:visible").first

        email_input.click()
        email_input.fill(CCR_EMAIL)
        time.sleep(0.5)
        pass_input.click()
        pass_input.fill(CCR_PASSWORD)
        time.sleep(0.5)

        submit_btn = page.locator(
            "form button[type='submit']:visible, form input[type='submit']:visible, button:visible:has-text('Log in'), button:visible:has-text('Sign in'), button:visible:has-text('Login')"
        ).first
        if submit_btn.count() > 0:
            submit_btn.click()
        else:
            pass_input.press("Enter")

        print("Login submit kiya, dashboard load hone ka wait...")
        time.sleep(5)
        wait_for_page_ready(page)
        dismiss_popups(page)

        # 3. Model / Stream name par click karein
        print(f"Dashboard par '{STREAM_NAME}' dhoondh rahe hain...")
        found = find_and_click_stream(page, STREAM_NAME, max_scrolls=8)

        if not found:
            print("Dashboard par nahi mila, ab 3-line menu / Streams khol rahe hain...")
            try_open_streams_menu(page)
            found = find_and_click_stream(page, STREAM_NAME, max_scrolls=25)

        if not found:
            raise RuntimeError(f"Model/Stream '{STREAM_NAME}' kahin nahi mila.")

        # 4. Model page par sabse upar wale thumbnail par click karein
        if not captured_urls:
            print("Model page khul gaya, ab sabse upar wale video thumbnail par click kar rahe hain...")
            page = click_top_thumbnail(page, context)

        # 5. Video player page par play trigger karein
        if not captured_urls:
            trigger_video_play(page, captured_urls)

        # Stream URL capture hone ka wait (main page + iframes dono check karein)
        for _ in range(15):
            if captured_urls:
                # 3 second extra wait taaki agar master playlist/main stream aaye toh woh bhi capture ho jaye
                time.sleep(3)
                break
            for frame in page.frames:
                try:
                    src = frame.evaluate("""() => {
                        const v = document.querySelector('video');
                        if (v && v.currentSrc && !v.currentSrc.startsWith('blob:')) return v.currentSrc;
                        const s = document.querySelector('video source');
                        return s ? s.src : null;
                    }""")
                    if src and src not in captured_urls:
                        print(f"Video tag src mila: {src}")
                        captured_urls.append(src)
                except Exception:
                    continue
            time.sleep(1)

        referer = page.url
        export_netscape_cookies(context, COOKIES_FILE)
        browser.close()

    if not captured_urls:
        raise RuntimeError("Koi direct video ya m3u8 stream URL capture nahi hua. Screen recording check karein.")

    print(f"Total captured URLs ({len(captured_urls)}): {captured_urls}")
    best_url = select_best_media_url(captured_urls)
    print(f"Final selected stream URL: {best_url}")

    # Download start hone se pehle screen recording band karein
    stop_screen_recording()

    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", STREAM_NAME)
    output_template = str(DOWNLOAD_DIR / f"{safe_name}_%(id)s.%(ext)s")

    # Single connection + strict fragment check + direct original source quality (no re-encoding)
    cmd = [
        "yt-dlp",
        "--cookies", str(COOKIES_FILE),
        "--user-agent", user_agent,
        "--referer", referer,
        "--add-header", f"Origin:{SITE_URL}",
        "--remux-video", "mp4",
        "--concurrent-fragments", "1",
        "--abort-on-unavailable-fragment",
        "--retries", "25",
        "--fragment-retries", "25",
        "--file-access-retries", "10",
        "--retry-sleep", "http:exp=2:30",
        "--retry-sleep", "fragment:exp=2:30",
        "--newline",
        "--progress-delta", "10",
        "-o", output_template,
        best_url,
    ]

    print("yt-dlp download shuru ho raha hai (1 connection, original source quality, no fragment skip)...")
    subprocess.run(cmd, check=True)

    # Downloaded file verify karein
    mp4_files = list(DOWNLOAD_DIR.glob("*.mp4"))
    if not mp4_files:
        raise RuntimeError("Download ke baad downloads/ folder mein koi .mp4 file nahi mili!")

    for f in mp4_files:
        size_gb = f.stat().st_size / (1024 ** 3)
        print(f"Download complete: {f.name} | Exact Size: {size_gb:.2f} GB")


if __name__ == "__main__":
    main()
    
