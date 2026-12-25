import argparse
import glob
import hashlib
import html as html_lib
import json
import os
import re
import shutil
import tempfile
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock, Thread
from urllib.parse import parse_qs, quote, urlparse
from flask import Flask, jsonify, render_template_string, request
import undetected_chromedriver as uc
from save_voucher import (
    _build_chrome_options,
    _clear_uc_cache,
    _detect_chrome,
    _prepare_worker_driver_exe,
    uc_spawn_lock,
)

DEVICE_FINGERPRINT = (
    "HWTihtRES3NvN3Fr4tdD5Q==|"
    "k0lvLZbQl4EyQL3Jc1C7rfxZ0Eh+gO2DQZNWj9kaUtpql+7aDmlzHj2E2Ep56aVXaf48R/bFmajZoQ==|"
    "wgq93TY9RqducPCq|08|3"
)

LOGIN_URL = "https://shopee.vn/api/v4/account/login_by_password"
LOGIN_REFERRER = "https://shopee.vn/buyer/login?next=https%3A%2F%2Fshopee.vn%2F"

IVS_METHODS_URL = "https://shopee.vn/api/v4/anti_fraud/ivs/methods"
IVS_SELECT_URL = "https://shopee.vn/api/v4/anti_fraud/ivs/method/select"
IVS_EMAIL_VERIFY_URL = "https://shopee.vn/api/v4/anti_fraud/ivs/link/email_verify"
IVS_GET_STATUS_URL = "https://shopee.vn/api/v4/anti_fraud/ivs/link/get_status"
IVS_TOKEN_VERIFY_URL = "https://shopee.vn/api/v4/anti_fraud/ivs/token/verify"
IVS_LOGIN_URL = "https://shopee.vn/api/v4/account/basic/login_ivs"

IVS_REFERRER = "https://shopee.vn/verify/ivs?is_initial=true"
IVS_EMAIL_LINK_REFERRER = "https://shopee.vn/verify/email-link"
IVS_TOKEN_VERIFY_REFERRER = "https://shopee.vn/verify/ivs"
IVS_AUTHENTICATE_REFERRER = "https://shopee.vn/authenticate/ivs"
CHEAPLUXURYMAIL_LOGIN_URL = "https://cheapluxurymail.xyz/login"

EMAIL_LINK_METHOD = 8

BASE_HEADERS = {
    "accept": "application/json",
    "accept-language": "vi,en-US;q=0.9,en;q=0.8,fr-FR;q=0.7,fr;q=0.6",
    "content-type": "application/json",
    "x-api-source": "pc",
    "x-requested-with": "XMLHttpRequest",
    "x-shopee-language": "vi",
    "x-sz-sdk-version": "1.12.47",
}

_FETCH_JS = """
const callback = arguments[arguments.length - 1];
const url = arguments[0];
const headers = Object.assign({}, arguments[1] || {});
const bodyJson = arguments[2];

try {
    let csrfMatch = document.cookie.match(/csrftoken=([^;]+)/);
    if (csrfMatch && csrfMatch[1]) {
        headers['x-csrftoken'] = csrfMatch[1];
    }

    let ccd = null;
    try {
        let rawCcd = localStorage.getItem('shopee_webUnique_ccd');
        if (rawCcd) ccd = JSON.parse(rawCcd);
    } catch (e) {
        ccd = localStorage.getItem('shopee_webUnique_ccd');
    }
    if (!ccd) {
        let ccdMatch = document.cookie.match(/shopee_webUnique_ccd=([^;]+)/);
        if (ccdMatch && ccdMatch[1]) ccd = decodeURIComponent(ccdMatch[1]);
    }
    if (!ccd) {
        try {
            let dpHeaders = document.cookie.match(/dp-headers-ssr=([^;]+)/);
            if (dpHeaders) {
                let parsed = JSON.parse(decodeURIComponent(dpHeaders[1]));
                if (parsed && parsed.headers && parsed.headers['sz-token']) {
                    ccd = parsed.headers['sz-token'];
                }
            }
        } catch (e) {}
    }
    if (ccd) {
        headers['af-ac-enc-sz-token'] = ccd;
    }

    let sapid = null;
    try {
        sapid = localStorage.getItem('_sapid');
    } catch (e) {}
    if (!sapid) {
        let sapMatch = document.cookie.match(/_sapid=([^;]+)/);
        if (sapMatch && sapMatch[1]) sapid = decodeURIComponent(sapMatch[1]);
    }
    if (sapid && !headers['x-sap-ri']) {
        headers['x-sap-ri'] = sapid;
    }

    const xhr = new XMLHttpRequest();
    xhr.open("POST", url, true);
    xhr.withCredentials = true;
    xhr.timeout = 15000;
    for (const [k, v] of Object.entries(headers)) {
        if (v !== undefined && v !== null) {
            xhr.setRequestHeader(k, String(v));
        }
    }
    xhr.onload = function () {
        const text = xhr.responseText || "";
        try {
            callback({ status: xhr.status, data: JSON.parse(text) });
        } catch (parseErr) {
            callback({ status: xhr.status, raw_text: text });
        }
    };
    xhr.onerror = function () {
        callback({ error: "XHR Error", message: "Network error" });
    };
    xhr.ontimeout = function () {
        callback({ error: "XHR Timeout", message: "Request timed out" });
    };
    xhr.send(bodyJson);
} catch (outerErr) {
    callback({ error: "JS Error", message: outerErr.toString() });
}
"""


def _make_headers(**overrides):
    headers = dict(BASE_HEADERS)
    headers.update(overrides)
    return headers


def hash_shopee_password(password):
    """Mã hóa mật khẩu theo chuẩn Shopee (SHA-256 của MD5 hex)."""
    md5_hex = hashlib.md5(password.encode("utf-8")).hexdigest()
    return hashlib.sha256(md5_hex.encode("utf-8")).hexdigest()


def build_login_payload(account, password, already_hashed=False, device_fingerprint=None):
    """Tạo payload JSON cho API login_by_password (hỗ trợ email hoặc username)."""
    password_hash = password if already_hashed else hash_shopee_password(password)
    account_field = "email" if "@" in account else "username"
    fp = device_fingerprint or DEVICE_FINGERPRINT
    return {
        account_field: account,
        "password": password_hash,
        "support_ivs": True,
        "stay_logged_in": True,
        "client_identifier": {
            "security_device_fingerprint": fp,
        },
    }


def run_browser_fetch(driver, url, headers, payload, referrer):
    """Chạy JS fetch trong ngữ cảnh trang Shopee của trình duyệt Chrome."""
    driver.set_script_timeout(20)
    try:
        return driver.execute_async_script(
            _FETCH_JS,
            url,
            headers,
            json.dumps(payload, separators=(",", ":")),
            referrer,
        )
    except Exception as e:
        return {"error": "Script Timeout", "message": str(e)}


def _extract_field(result, *keys):
    """Tìm giá trị đầu tiên khớp trong response.data hoặc response.data.data."""
    if not isinstance(result, dict):
        return None
    data = result.get("data")
    if not isinstance(data, dict):
        return None
    inner = data.get("data")
    for obj in (data, inner):
        if not isinstance(obj, dict):
            continue
        for key in keys:
            if obj.get(key):
                return obj[key]
    return None


def _extract_from_result_or_url(result, field_names, query_param):
    """Tìm giá trị từ response.data(.data) hoặc từ query string trong URL chuyển hướng."""
    token = _extract_field(result, *field_names)
    if token:
        return token
    data = result.get("data") if isinstance(result, dict) else None
    if isinstance(data, dict):
        inner = data.get("data")
        for obj in (data, inner):
            if not isinstance(obj, dict):
                continue
            for key in ("ivs_url", "redirect_url", "verify_url"):
                val = obj.get(key)
                if isinstance(val, str) and f"{query_param}=" in val:
                    qs = parse_qs(urlparse(val).query)
                    if qs.get(query_param):
                        return qs[query_param][0]
    return None


def extract_u_token(login_result):
    """Tìm u_token từ phản hồi login_by_password (trực tiếp hoặc trong URL IVS)."""
    return _extract_from_result_or_url(login_result, ("u_token", "ivs_token"), "u_token")


def extract_ivs_flow_no(login_result):
    """Tìm ivs_flow_no từ phản hồi login_by_password hoặc tạo UUID mới."""
    return (
        _extract_from_result_or_url(login_result, ("ivs_flow_no", "flow_no"), "ivs_flow_no")
        or str(uuid.uuid4())
    )


def step_ivs_methods(driver, u_token, event=1):
    """Bước 2: Lấy danh sách phương thức xác minh IVS."""
    referrer = f"{IVS_REFERRER}&u_token={quote(u_token, safe='')}"
    return run_browser_fetch(
        driver,
        IVS_METHODS_URL,
        _make_headers(**{"x-app-type": "undefined"}),
        {"event": event, "u_token": u_token},
        referrer,
    )


def find_method_v_token(methods_result, method_type=EMAIL_LINK_METHOD):
    """Lấy v_token của phương thức xác minh (mặc định type=8: EmailLink)."""
    items = _extract_field(methods_result, "data")
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict) and item.get("type") == method_type and item.get("v_token"):
                return item["v_token"]
    return None


def step_ivs_select(driver, v_token, u_token, method=EMAIL_LINK_METHOD, event=1):
    """Bước 3a: Chọn phương thức xác minh IVS."""
    return run_browser_fetch(
        driver,
        IVS_SELECT_URL,
        _make_headers(**{"x-app-type": ""}),
        {"v_token": v_token, "method": method, "event": event, "u_token": u_token},
        IVS_REFERRER,
    )


def step_email_verify(driver, v_token, u_token, device_fingerprint=None):
    """Bước 3b: Gửi yêu cầu gửi link xác minh qua email."""
    fp = device_fingerprint or DEVICE_FINGERPRINT
    return run_browser_fetch(
        driver,
        IVS_EMAIL_VERIFY_URL,
        _make_headers(),
        {
            "v_token": v_token,
            "request_id": u_token,
            "new_sender_meta": {"security_device_fingerprint": fp},
        },
        IVS_EMAIL_LINK_REFERRER,
    )


def step_get_status(driver, r_token):
    """Bước 4: Kiểm tra trạng thái đã bấm link xác minh email chưa."""
    return run_browser_fetch(
        driver,
        IVS_GET_STATUS_URL,
        _make_headers(),
        {"r_token": r_token},
        IVS_EMAIL_LINK_REFERRER,
    )


def step_token_verify(
    driver, u_token, r_token, v_token, method=EMAIL_LINK_METHOD, event=1, device_fingerprint=None
):
    """Bước 5: Xác nhận IVS token sau khi email đã được xác minh."""
    fp = device_fingerprint or DEVICE_FINGERPRINT
    return run_browser_fetch(
        driver,
        IVS_TOKEN_VERIFY_URL,
        _make_headers(**{"x-app-type": "undefined"}),
        {
            "method_name": method,
            "event": event,
            "u_token": u_token,
            "r_token": r_token,
            "v_token": v_token,
            "misc": {"operation": 0},
            "security_device_fingerprint": fp,
        },
        IVS_TOKEN_VERIFY_REFERRER,
    )


def step_login_ivs(driver, ivs_flow_no, ivs_signature, ivs_method=EMAIL_LINK_METHOD, device_fingerprint=None):
    """Bước 6: Hoàn tất đăng nhập với ivs_signature để nhận session/SPC_ST."""
    fp = device_fingerprint or DEVICE_FINGERPRINT
    clean_headers = {
        "accept": "application/json",
        "accept-language": "vi,en-US;q=0.9,en;q=0.8",
        "content-type": "application/json",
        "x-api-source": "pc",
        "x-requested-with": "XMLHttpRequest",
        "x-shopee-language": "vi",
        "x-sz-sdk-version": "1.12.47",
    }
    return run_browser_fetch(
        driver,
        IVS_LOGIN_URL,
        clean_headers,
        {
            "is_user_login": True,
            "is_web": True,
            "ivs_flow_no": ivs_flow_no,
            "ivs_signature": ivs_signature,
            "ivs_method": ivs_method,
            "stay_logged_in": True,
            "device_sz_fingerprint": fp,
        },
        IVS_AUTHENTICATE_REFERRER,
    )


def fetch_cheapluxury_emails(email_addr, email_password):
    """Đăng nhập cheapluxurymail.xyz/login để lấy danh sách email trong hộp thư."""
    payload = json.dumps({"email": email_addr, "password": email_password}).encode("utf-8")
    req = urllib.request.Request(
        CHEAPLUXURYMAIL_LOGIN_URL,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    return (data.get("data") or {}).get("emails") or []


def extract_shopee_verify_link(email_item):
    """Trích xuất link xác minh Shopee (ưu tiên shp.ee/dlink hoặc link verify, bỏ qua tracking/ảnh)."""
    raw_parts = [
        str(email_item.get("body_html") or ""),
        str(email_item.get("body_text") or ""),
    ]
    urls = []
    for part in raw_parts:
        unescaped = html_lib.unescape(part)
        for m in re.findall(r"https?://[^\s\"'<>]+", unescaped):
            cleaned = m.rstrip(").,;")
            if cleaned not in urls:
                urls.append(cleaned)

    def _is_ignored(u):
        low = u.lower()
        return (
            "tracking.security.shopee" in low
            or "/tracking/" in low
            or "cf.shopee." in low
            or "f.shopee." in low
            or "help.shopee." in low
            or "/docs/" in low
            or "/legaldoc/" in low
        )

    for url in urls:
        low = url.lower()
        if not _is_ignored(url) and "shp.ee/dlink/" in low:
            return url
    for url in urls:
        low = url.lower()
        if not _is_ignored(url) and "shopee." in low and any(k in low for k in ("verify", "ivs", "email", "token", "r_token")):
            return url
    for url in urls:
        low = url.lower()
        if not _is_ignored(url) and "shp.ee" in low:
            return url
    return None


def _open_verify_link_in_browser(driver, verify_url):
    """Mở link xác minh trong tab mới của Chrome đang chạy để hoàn tất xác minh."""
    original_handle = driver.current_window_handle
    try:
        driver.switch_to.new_window("tab")
        driver.get(verify_url)
        time.sleep(3)
    finally:
        try:
            if driver.current_window_handle != original_handle:
                driver.close()
        except Exception:
            pass
        try:
            driver.switch_to.window(original_handle)
        except Exception:
            pass


def _email_unique_key(email_item):
    """Tạo khóa duy nhất cho email (API cheapluxurymail dùng message_id thay vì id)."""
    return (
        email_item.get("message_id")
        or email_item.get("id")
        or f"{email_item.get('date', '')}|{email_item.get('subject', '')}"
    )


def _is_link_verified(status_res):
    """Kiểm tra phản hồi get_status đã xác minh thành công chưa (link_status == 2)."""
    link_status = _extract_field(status_res, "link_status")
    if link_status is not None:
        return link_status in (2, "verified", "success")
    status_val = _extract_field(status_res, "status", "verify_status", "is_verified")
    return status_val in (True, 2, "verified", "success")


def auto_verify_email_and_poll(
    driver,
    r_token,
    email_addr=None,
    email_password=None,
    seen_email_ids=None,
    timeout_seconds=120,
    interval_seconds=3,
    on_progress=None,
):
    """Tự động đọc email từ cheapluxurymail.xyz, mở link xác minh và poll get_status."""
    seen_ids = set(seen_email_ids or ())
    clicked_link = None
    deadline = time.time() + timeout_seconds
    last_status = None

    while time.time() < deadline:
        if email_addr and email_password and not clicked_link:
            try:
                emails = fetch_cheapluxury_emails(email_addr, email_password)
                for item in emails:
                    eid = _email_unique_key(item)
                    if eid in seen_ids:
                        continue
                    haystack = " ".join([
                        str(item.get("from_addr") or ""),
                        str(item.get("subject") or ""),
                        str(item.get("body_text") or ""),
                    ]).lower()
                    if "shopee" not in haystack:
                        continue
                    link = extract_shopee_verify_link(item)
                    if link:
                        clicked_link = link
                        print(f"🔗 Mở link xác minh: {link}")
                        if on_progress:
                            on_progress("Bước 4: Đã tìm thấy link email, đang mở xác minh...")
                        _open_verify_link_in_browser(driver, link)
                        break
            except Exception as e:
                print(f"⚠️ Lỗi đọc cheapluxurymail: {e}")

        last_status = step_get_status(driver, r_token)
        if _is_link_verified(last_status):
            return last_status, True, clicked_link
        if stop_event.is_set():
            return last_status, False, clicked_link
        time.sleep(interval_seconds)

    return last_status, False, clicked_link


def poll_email_status(driver, r_token, timeout_seconds=120, interval_seconds=3):
    """Chờ người dùng bấm link xác minh trong email bằng cách poll get_status."""
    deadline = time.time() + timeout_seconds
    last_status = None
    while time.time() < deadline:
        last_status = step_get_status(driver, r_token)
        if _is_link_verified(last_status):
            return last_status, True
        time.sleep(interval_seconds)
    return last_status, False


def _cleanup_profile_dir(profile_dir, retries=5, delay=0.5):
    """Xóa triệt để thư mục profile Chrome (thử lại nếu Windows chưa nhả lock)."""
    if not profile_dir or not os.path.exists(profile_dir):
        return
    for attempt in range(retries):
        try:
            shutil.rmtree(profile_dir)
            return
        except Exception:
            if attempt < retries - 1:
                time.sleep(delay)
    shutil.rmtree(profile_dir, ignore_errors=True)


active_profiles_lock = Lock()
active_profile_dirs = set()


def _cleanup_stale_profiles():
    """Dọn toàn bộ profile Chrome cũ còn sót từ các lần chạy trước (trừ profile đang chạy)."""
    pattern = os.path.join(tempfile.gettempdir(), "shopee_login_chrome_*")
    with active_profiles_lock:
        in_use = set(active_profile_dirs)
    for stale_dir in glob.glob(pattern):
        if os.path.abspath(stale_dir) in in_use:
            continue
        _cleanup_profile_dir(stale_dir, retries=2, delay=0.2)


def _clear_browser_state(driver):
    """Xóa toàn bộ cookie, cache và storage của trình duyệt trước khi đóng."""
    try:
        driver.delete_all_cookies()
    except Exception:
        pass
    try:
        driver.execute_cdp_cmd("Network.clearBrowserCookies", {})
        driver.execute_cdp_cmd("Network.clearBrowserCache", {})
        driver.execute_cdp_cmd(
            "Storage.clearDataForOrigin",
            {"origin": "https://shopee.vn", "storageTypes": "all"},
        )
    except Exception:
        pass
    try:
        driver.execute_script(
            "try { localStorage.clear(); sessionStorage.clear(); } catch(e) {}"
        )
    except Exception:
        pass


def parse_proxy(proxy_str):
    """Phân tích chuỗi proxy: ip:port, scheme://ip:port, user:pass@ip:port, ip:port:user:pass."""
    if not proxy_str:
        return None
    raw = str(proxy_str).strip()
    if not raw:
        return None

    if "://" not in raw and raw.count(":") == 3 and "@" not in raw:
        host, port, user, pwd = raw.split(":", 3)
        return {
            "scheme": "http",
            "host": host.strip(),
            "port": int(port.strip()),
            "username": user.strip(),
            "password": pwd.strip(),
        }

    normalized = raw if "://" in raw else f"http://{raw}"
    parsed = urlparse(normalized)
    if not parsed.hostname or not parsed.port:
        raise ValueError(f"Proxy không hợp lệ: {proxy_str}")
    return {
        "scheme": (parsed.scheme or "http").lower(),
        "host": parsed.hostname,
        "port": parsed.port,
        "username": parsed.username,
        "password": parsed.password,
    }


def _create_proxy_auth_extension(profile_dir, proxy_info):
    """Tạo extension Chrome tạm trong profile_dir để xác thực proxy có user/pass."""
    ext_dir = os.path.join(profile_dir, "proxy_auth_ext")
    os.makedirs(ext_dir, exist_ok=True)

    manifest = {
        "version": "1.0.0",
        "manifest_version": 3,
        "name": "Shopee Proxy Auth",
        "permissions": ["proxy", "webRequest", "webRequestAuthProvider"],
        "host_permissions": ["<all_urls>"],
        "background": {"service_worker": "background.js"},
    }
    background_js = f"""
const config = {{
    mode: "fixed_servers",
    rules: {{
        singleProxy: {{
            scheme: {json.dumps(proxy_info["scheme"])},
            host: {json.dumps(proxy_info["host"])},
            port: {int(proxy_info["port"])}
        }},
        bypassList: ["localhost", "127.0.0.1"]
    }}
}};
chrome.proxy.settings.set({{ value: config, scope: "regular" }}, () => {{}});
chrome.webRequest.onAuthRequired.addListener(
    () => ({{
        authCredentials: {{
            username: {json.dumps(proxy_info["username"])},
            password: {json.dumps(proxy_info["password"])}
        }}
    }}),
    {{ urls: ["<all_urls>"] }},
    ["blocking"]
);
"""
    with open(os.path.join(ext_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    with open(os.path.join(ext_dir, "background.js"), "w", encoding="utf-8") as f:
        f.write(background_js.strip())
    return ext_dir


def _create_driver_with_proxy(profile_dir, proxy=None):
    """Khởi tạo Chrome mới theo save-voucher, có hỗ trợ proxy (kể cả user:pass)."""
    proxy_info = parse_proxy(proxy)
    chrome_exe, chrome_major = _detect_chrome()
    ext_dir = None
    if proxy_info and proxy_info.get("username") is not None:
        ext_dir = _create_proxy_auth_extension(profile_dir, proxy_info)

    def _spawn(use_version_main=True):
        options = _build_chrome_options(profile_dir, chrome_major)
        if ext_dir:
            options.add_argument(f"--load-extension={ext_dir}")
        elif proxy_info:
            options.add_argument(
                f"--proxy-server={proxy_info['scheme']}://{proxy_info['host']}:{proxy_info['port']}"
            )
        uc_kwargs = {"options": options}
        if chrome_exe:
            uc_kwargs["browser_executable_path"] = chrome_exe
        if use_version_main and chrome_major:
            uc_kwargs["version_main"] = chrome_major
        worker_driver = _prepare_worker_driver_exe(profile_dir, chrome_major if use_version_main else None)
        if worker_driver:
            uc_kwargs["driver_executable_path"] = worker_driver
        return uc.Chrome(**uc_kwargs)

    with uc_spawn_lock:
        proxy_label = f" (proxy {proxy_info['host']}:{proxy_info['port']})" if proxy_info else ""
        print(f"🆕 [Browser #1] Khởi tạo Chrome (v{chrome_major or 'auto'}){proxy_label}...")
        try:
            driver = _spawn(use_version_main=True)
        except Exception as first_err:
            print(f"⚠️ [Browser #1] Lỗi khởi tạo ({first_err}), xóa cache chromedriver và thử lại...")
            _clear_uc_cache()
            try:
                driver = _spawn(use_version_main=True)
            except Exception:
                driver = _spawn(use_version_main=False)

    print("🌐 [Browser #1] Đang nạp cookie & fingerprint bảo mật từ Shopee...")
    driver.get("https://shopee.vn/buyer/login")
    for _ in range(16):
        time.sleep(0.5)
        try:
            if driver.execute_script("return Boolean(localStorage.getItem('shopee_webUnique_ccd'));"):
                break
        except Exception:
            pass
    print("✅ [Browser #1] Sẵn sàng!")
    return driver


def _get_browser_fingerprint(driver):
    """Đọc shopee_webUnique_ccd trực tiếp từ trình duyệt để làm security_device_fingerprint."""
    try:
        fp = driver.execute_script("""
            let raw = localStorage.getItem('shopee_webUnique_ccd');
            if (raw) {
                try { return JSON.parse(raw); } catch (e) { return raw; }
            }
            let m = document.cookie.match(/shopee_webUnique_ccd=([^;]+)/);
            return m && m[1] ? decodeURIComponent(m[1]) : null;
        """)
        if fp and isinstance(fp, str):
            return fp
    except Exception:
        pass
    return DEVICE_FINGERPRINT


def parse_pair(value):
    """Tách chuỗi dạng tk|mk thành (tk, mk)."""
    if not value or "|" not in str(value):
        return None, None
    left, right = str(value).strip().split("|", 1)
    left, right = left.strip(), right.strip()
    return (left, right) if left and right else (None, None)


def _attach_session_cookies(driver, target_dict):
    """Đọc cookie SPC_ST và SPC_F từ trình duyệt gắn vào kết quả."""
    cookies = {c["name"]: c["value"] for c in driver.get_cookies()}
    if "SPC_ST" in cookies:
        target_dict["spc_st"] = cookies["SPC_ST"]
    if "SPC_F" in cookies:
        target_dict["spc_f"] = cookies["SPC_F"]


def run_flow(
    username=None,
    password=None,
    already_hashed=False,
    u_token=None,
    poll_timeout=120,
    proxy=None,
    email_user=None,
    email_password=None,
    on_progress=None,
):
    """Mở Chrome mới hoàn toàn cho 1 tài khoản, chạy luồng login + IVS rồi xóa sạch dữ liệu."""
    def _notify(step_msg):
        if on_progress:
            on_progress(step_msg)

    _notify("Đang dọn profile cũ & mở Chrome mới...")
    _cleanup_stale_profiles()
    profile_dir = tempfile.mkdtemp(prefix="shopee_login_chrome_")
    with active_profiles_lock:
        active_profile_dirs.add(os.path.abspath(profile_dir))
    driver = None
    try:
        driver = _create_driver_with_proxy(profile_dir, proxy=proxy)
        browser_fp = _get_browser_fingerprint(driver)
        output = {}

        ivs_flow_no = str(uuid.uuid4())
        if username and password:
            _notify("Bước 1: Đang gửi login_by_password...")
            login_payload = build_login_payload(
                username, password, already_hashed=already_hashed, device_fingerprint=browser_fp
            )
            login_result = run_browser_fetch(
                driver, LOGIN_URL, _make_headers(), login_payload, LOGIN_REFERRER
            )
            _attach_session_cookies(driver, login_result)
            output["login"] = login_result

            if not u_token:
                u_token = extract_u_token(login_result)
            ivs_flow_no = extract_ivs_flow_no(login_result)

        if u_token:
            _notify("Bước 2: Đang lấy phương thức IVS...")
            methods_res = step_ivs_methods(driver, u_token)
            output["ivs_methods"] = methods_res

            v_token = find_method_v_token(methods_res, EMAIL_LINK_METHOD)
            if v_token:
                seen_email_ids = set()
                if email_user and email_password:
                    try:
                        seen_email_ids = {
                            _email_unique_key(e)
                            for e in fetch_cheapluxury_emails(email_user, email_password)
                        }
                    except Exception:
                        pass

                _notify("Bước 3: Đang chọn xác minh email & gửi link...")
                output["ivs_select"] = step_ivs_select(driver, v_token, u_token)
                email_res = step_email_verify(driver, v_token, u_token, device_fingerprint=browser_fp)
                output["email_verify"] = email_res

                r_token = _extract_field(email_res, "r_token")
                if r_token:
                    _notify(
                        "Bước 4: Đang tự động đọc cheapluxurymail & xác minh..."
                        if (email_user and email_password)
                        else "Bước 4: Đang chờ bấm link xác minh email..."
                    )
                    print("📧 Đã gửi email xác minh. Đang chờ xác minh qua get_status...")
                    status_res, verified, clicked_link = auto_verify_email_and_poll(
                        driver,
                        r_token,
                        email_addr=email_user,
                        email_password=email_password,
                        seen_email_ids=seen_email_ids,
                        timeout_seconds=poll_timeout,
                        on_progress=_notify,
                    )
                    if clicked_link:
                        output["verify_link"] = clicked_link
                    output["get_status"] = status_res
                    if verified:
                        _notify("Bước 5: Đang xác nhận IVS token...")
                        token_res = None
                        ivs_signature = None
                        for attempt in range(3):
                            token_res = step_token_verify(
                                driver, u_token, r_token, v_token, device_fingerprint=browser_fp
                            )
                            ivs_signature = _extract_field(
                                token_res, "ivs_signature", "signature", "verify_token", "token"
                            )
                            err_code = (
                                token_res.get("data", {}).get("error")
                                if isinstance(token_res, dict) and isinstance(token_res.get("data"), dict)
                                else None
                            )
                            if ivs_signature or err_code != 90309999 or attempt == 2:
                                break
                            _notify(f"Bước 5: Gặp 90309999, thử lại lần {attempt + 1}/2...")
                            time.sleep(2)
                        output["token_verify"] = token_res
                        if ivs_signature:
                            _notify("Bước 6: Đang hoàn tất login_ivs...")
                            login_ivs_res = step_login_ivs(
                                driver, ivs_flow_no, ivs_signature, device_fingerprint=browser_fp
                            )
                            _attach_session_cookies(driver, login_ivs_res)
                            output["login_ivs"] = login_ivs_res

        print(json.dumps(output, ensure_ascii=False, indent=2))
        return output
    finally:
        _notify("Đang xóa toàn bộ dữ liệu trình duyệt...")
        if driver:
            _clear_browser_state(driver)
            try:
                driver.quit()
            except Exception:
                pass
        _cleanup_profile_dir(profile_dir)
        with active_profiles_lock:
            active_profile_dirs.discard(os.path.abspath(profile_dir))


# ============================================================
# WEB DASHBOARD (FLASK)
# ============================================================
app = Flask(__name__)
jobs_lock = Lock()
jobs_store = []
job_counter = 0
stop_event = Event()

DASHBOARD_HTML = """
<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Shopee Login & IVS Dashboard</title>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: 'Inter', sans-serif;
      background: #0a0a1a;
      color: #e5e7eb;
      min-height: 100vh;
      padding: 28px 18px;
    }
    .container { max-width: 1040px; margin: 0 auto; }
    .header { text-align: center; margin-bottom: 24px; }
    .header h1 {
      font-size: 26px; font-weight: 700;
      background: linear-gradient(135deg, #ee4e2e, #ff8a5c);
      -webkit-background-clip: text; -webkit-text-fill-color: transparent;
      margin-bottom: 6px;
    }
    .header p { color: #9ca3af; font-size: 13px; }
    .card {
      background: rgba(255,255,255,0.03);
      border: 1px solid rgba(255,255,255,0.08);
      border-radius: 14px;
      padding: 20px;
      margin-bottom: 18px;
    }
    .tabs { display: flex; gap: 8px; margin-bottom: 16px; }
    .tab-btn {
      padding: 8px 14px; border-radius: 8px; border: 1px solid rgba(255,255,255,0.12);
      background: transparent; color: #9ca3af; cursor: pointer; font-size: 13px; font-weight: 600;
    }
    .tab-btn.active { background: #ee4e2e; border-color: #ee4e2e; color: #fff; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; }
    label { display: block; font-size: 12px; color: #9ca3af; margin-bottom: 6px; }
    input, textarea {
      width: 100%; padding: 10px 12px; border-radius: 8px;
      border: 1px solid rgba(255,255,255,0.12); background: rgba(0,0,0,0.35);
      color: #f3f4f6; font-size: 13px; font-family: inherit;
    }
    textarea { min-height: 110px; resize: vertical; font-family: monospace; }
    .row-actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; margin-top: 14px; }
    .checkbox-wrap { display: inline-flex; align-items: center; gap: 8px; font-size: 13px; color: #cbd5e1; cursor: pointer; }
    .checkbox-wrap input { width: auto; }
    .btn {
      padding: 10px 16px; border-radius: 8px; border: none; cursor: pointer;
      font-size: 13px; font-weight: 600; transition: opacity 0.15s;
    }
    .btn:hover { opacity: 0.9; }
    .btn-primary { background: linear-gradient(135deg, #ee4e2e, #ff6b35); color: #fff; }
    .btn-secondary { background: rgba(255,255,255,0.08); color: #e5e7eb; }
    .btn-danger { background: rgba(239,68,68,0.22); color: #fca5a5; border: 1px solid rgba(239,68,68,0.4); }
    .stats { display: flex; gap: 14px; flex-wrap: wrap; font-size: 13px; color: #9ca3af; margin-bottom: 12px; }
    .stats b { color: #f9fafb; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 10px 8px; border-bottom: 1px solid rgba(255,255,255,0.07); vertical-align: top; }
    th { color: #9ca3af; font-weight: 600; font-size: 12px; }
    .badge { display: inline-block; padding: 3px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; }
    .badge-queued { background: rgba(148,163,184,0.18); color: #cbd5e1; }
    .badge-running { background: rgba(59,130,246,0.2); color: #93c5fd; }
    .badge-done { background: rgba(34,197,94,0.2); color: #86efac; }
    .badge-error { background: rgba(239,68,68,0.2); color: #fca5a5; }
    .badge-stopped { background: rgba(245,158,11,0.2); color: #fcd34d; }
    .mono { font-family: monospace; font-size: 12px; word-break: break-all; }
    .mini-btn {
      padding: 4px 8px; border-radius: 6px; border: 1px solid rgba(255,255,255,0.14);
      background: rgba(255,255,255,0.06); color: #e5e7eb; font-size: 11px; cursor: pointer;
    }
    pre {
      margin-top: 8px; padding: 10px; border-radius: 8px; background: rgba(0,0,0,0.45);
      max-height: 220px; overflow: auto; font-size: 11px; color: #cbd5e1;
    }
    .hidden { display: none; }
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>Shopee Login & IVS Dashboard</h1>
      <p>Mỗi tài khoản chạy trên 1 Chrome sạch riêng biệt, hỗ trợ Proxy & tự động xóa dữ liệu sau khi xong</p>
    </div>

    <div class="card">
      <div class="tabs">
        <button class="tab-btn active" id="tabSingleBtn" onclick="switchTab('single')">1 Tài khoản</button>
        <button class="tab-btn" id="tabBatchBtn" onclick="switchTab('batch')">Nhiều tài khoản</button>
      </div>

      <div id="singlePane">
        <div class="grid">
          <div>
            <label>Định dạng (<code>email_shopee|mk_shopee|mk_email</code>)</label>
            <input id="singleCombo" placeholder="email_shopee|mk_shopee|mk_email" />
          </div>
          <div>
            <label>Proxy (tùy chọn)</label>
            <input id="singleProxy" placeholder="ip:port hoặc ip:port:user:pass" />
          </div>
          <div>
            <label>Chờ xác minh email (giây)</label>
            <input id="singleTimeout" type="number" value="120" min="10" max="600" />
          </div>
        </div>
      </div>

      <div id="batchPane" class="hidden">
        <div class="grid">
          <div>
            <label>Danh sách tài khoản (mỗi dòng: <code>tk|mk|mk_email</code>)</label>
            <textarea id="batchLines" placeholder="user1@annnek.dpdns.org|MatKhauShopee1|MatKhauMail1&#10;user2@annnek.dpdns.org|MatKhauShopee2|MatKhauMail2"></textarea>
          </div>
          <div>
            <label>Danh sách Proxy HTTP (mỗi dòng 1 proxy, tự xoay vòng theo TK)</label>
            <textarea id="batchProxies" placeholder="1.2.3.4:8080:user:pass&#10;http://user:pass@1.2.3.4:8080&#10;1.2.3.4:8080"></textarea>
          </div>
        </div>
        <div style="margin-top:10px; max-width:220px;">
          <label>Số luồng chạy song song (1 - 10)</label>
          <input id="batchThreads" type="number" value="3" min="1" max="10" />
        </div>
      </div>

      <div class="row-actions">
        <label class="checkbox-wrap">
          <input type="checkbox" id="alreadyHashed" />
          Mật khẩu đã mã hóa SHA-256(MD5)
        </label>
        <div style="display:flex; gap:8px;">
          <button class="btn btn-danger" onclick="stopJobs()">Dừng</button>
          <button class="btn btn-secondary" onclick="clearFinished()">Xóa đã xong</button>
          <button class="btn btn-primary" onclick="startJobs()">Bắt đầu đăng nhập</button>
        </div>
      </div>

      <div class="row-actions" style="border-top:1px solid rgba(255,255,255,0.08); padding-top:12px;">
        <div style="display:flex; flex-wrap:wrap; gap:14px; align-items:center;">
          <span style="font-size:12px; color:#9ca3af; font-weight:600;">Lọc:</span>
          <label class="checkbox-wrap"><input type="checkbox" id="copyDone" checked /> Thành công</label>
          <label class="checkbox-wrap"><input type="checkbox" id="copyError" /> Thất bại</label>
          <span style="font-size:12px; color:#9ca3af; font-weight:600; margin-left:8px;">Trường copy:</span>
          <label class="checkbox-wrap"><input type="checkbox" id="fieldTk" checked /> tk</label>
          <label class="checkbox-wrap"><input type="checkbox" id="fieldMk" checked /> mk</label>
          <label class="checkbox-wrap"><input type="checkbox" id="fieldSpcF" checked /> spc_f</label>
          <label class="checkbox-wrap"><input type="checkbox" id="fieldSpcSt" checked /> spc_st</label>
        </div>
        <button class="btn btn-secondary" onclick="copyCustom()">Copy theo tùy chọn</button>
      </div>
    </div>

    <div class="card">
      <div class="stats" id="statsBar">Tổng: <b>0</b> | Đang chạy: <b>0</b> | Thành công: <b>0</b> | Lỗi: <b>0</b></div>
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>Tài khoản</th>
            <th>Proxy</th>
            <th>Trạng thái & Bước</th>
            <th>SPC_ST / Kết quả</th>
            <th>Chi tiết</th>
          </tr>
        </thead>
        <tbody id="jobsBody"></tbody>
      </table>
    </div>
  </div>

  <script>
    let currentTab = 'single';
    let latestJobs = [];
    const expanded = new Set();

    function switchTab(tab) {
      currentTab = tab;
      document.getElementById('singlePane').classList.toggle('hidden', tab !== 'single');
      document.getElementById('batchPane').classList.toggle('hidden', tab !== 'batch');
      document.getElementById('tabSingleBtn').classList.toggle('active', tab === 'single');
      document.getElementById('tabBatchBtn').classList.toggle('active', tab === 'batch');
    }

    async function startJobs() {
      const already_hashed = document.getElementById('alreadyHashed').checked;
      const poll_timeout = parseInt(document.getElementById('singleTimeout').value || '120', 10);
      const threads = currentTab === 'batch'
        ? Math.max(1, Math.min(10, parseInt(document.getElementById('batchThreads').value || '3', 10)))
        : 1;
      let accounts = [];

      function parseAccountLine(line, fallbackProxy) {
        const parts = line.split('|').map(s => s.trim());
        if (parts.length < 2 || !parts[0] || !parts[1]) return null;
        const username = parts[0];
        const password = parts[1];
        let email_user = null, email_password = null, proxy = fallbackProxy || null;
        if (parts.length === 3) {
          email_user = username;
          email_password = parts[2] || null;
        } else if (parts.length === 4) {
          if (parts[2].includes('@')) {
            email_user = parts[2];
            email_password = parts[3] || null;
          } else {
            email_user = username;
            email_password = parts[2] || null;
            proxy = parts[3] || proxy;
          }
        } else if (parts.length >= 5) {
          email_user = parts[2] || username;
          email_password = parts[3] || null;
          proxy = parts[4] || proxy;
        }
        return { username, password, email_user, email_password, proxy };
      }

      if (currentTab === 'single') {
        const comboRaw = document.getElementById('singleCombo').value.trim();
        const proxy = document.getElementById('singleProxy').value.trim();
        const parsed = parseAccountLine(comboRaw, proxy);
        if (!parsed) {
          return alert('Vui lòng nhập theo định dạng email_shopee|mk_shopee|mk_email (hoặc email_shopee|mk_shopee).');
        }
        accounts.push(parsed);
      } else {
        const lines = document.getElementById('batchLines').value.split(/\\r?\\n/).map(s => s.trim()).filter(Boolean);
        const proxies = document.getElementById('batchProxies').value.split(/\\r?\\n/).map(s => s.trim()).filter(Boolean);
        lines.forEach((line, idx) => {
          const fallbackProxy = proxies.length ? proxies[idx % proxies.length] : null;
          const parsed = parseAccountLine(line, fallbackProxy);
          if (parsed) accounts.push(parsed);
        });
        if (!accounts.length) return alert('Không có dòng tài khoản hợp lệ.');
      }

      const res = await fetch('/api/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ accounts, already_hashed, poll_timeout, threads })
      });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Không thể khởi chạy');
      fetchJobs();
    }

    async function stopJobs() {
      await fetch('/api/stop', { method: 'POST' });
      fetchJobs();
    }

    async function clearFinished() {
      await fetch('/api/clear', { method: 'POST' });
      fetchJobs();
    }

    function copyText(text) {
      if (navigator.clipboard && window.isSecureContext) {
        return navigator.clipboard.writeText(text).catch(() => fallbackCopy(text));
      }
      fallbackCopy(text);
    }

    function fallbackCopy(text) {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.left = '-9999px';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
    }

    function copyCustom() {
      const wantDone = document.getElementById('copyDone').checked;
      const wantError = document.getElementById('copyError').checked;
      if (!wantDone && !wantError) return alert('Hãy chọn ít nhất Thành công hoặc Thất bại.');

      const useTk = document.getElementById('fieldTk').checked;
      const useMk = document.getElementById('fieldMk').checked;
      const useSpcF = document.getElementById('fieldSpcF').checked;
      const useSpcSt = document.getElementById('fieldSpcSt').checked;
      if (!useTk && !useMk && !useSpcF && !useSpcSt) {
        return alert('Hãy chọn ít nhất 1 trường (tk / mk / spc_f / spc_st).');
      }

      const filtered = latestJobs.filter(j =>
        (wantDone && j.status === 'done') || (wantError && j.status === 'error')
      );
      if (!filtered.length) return alert('Không có kết quả nào khớp bộ lọc.');

      const lines = filtered.map(j => {
        const cols = [];
        if (useTk) cols.push(j.username || '');
        if (useMk) cols.push(j.password || '');
        if (useSpcF) cols.push(j.spc_f || '');
        if (useSpcSt) cols.push(j.spc_st || '');
        return cols.join('|');
      });
      copyText(lines.join('\\n'));
      alert(`Đã copy ${lines.length} dòng.`);
    }

    function toggleRaw(id) {
      if (expanded.has(id)) expanded.delete(id);
      else expanded.add(id);
      renderJobs();
    }

    function escapeHtml(str) {
      return String(str || '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
    }

    function renderJobs() {
      const body = document.getElementById('jobsBody');
      const total = latestJobs.length;
      const running = latestJobs.filter(j => j.status === 'running' || j.status === 'queued').length;
      const done = latestJobs.filter(j => j.status === 'done' && j.spc_st).length;
      const err = latestJobs.filter(j => j.status === 'error').length;
      document.getElementById('statsBar').innerHTML =
        `Tổng: <b>${total}</b> | Đang xử lý: <b>${running}</b> | Có SPC_ST: <b>${done}</b> | Lỗi: <b>${err}</b>`;

      body.innerHTML = latestJobs.map(j => {
        const badgeCls = `badge-${j.status}`;
        const spcCell = j.spc_st
          ? `<div class="mono">${escapeHtml(j.spc_st.slice(0, 28))}...</div><button class="mini-btn" onclick="copyText('${escapeHtml(j.spc_st)}')">Copy SPC_ST</button>`
          : `<span style="color:#9ca3af">${escapeHtml(j.message || '-')}</span>`;
        const rawHtml = expanded.has(j.id) && j.result
          ? `<pre>${escapeHtml(JSON.stringify(j.result, null, 2))}</pre>`
          : '';
        return `
          <tr>
            <td>${j.id}</td>
            <td class="mono">${escapeHtml(j.username)}</td>
            <td class="mono">${escapeHtml(j.proxy || '-')}</td>
            <td><span class="badge ${badgeCls}">${escapeHtml(j.status)}</span><div style="margin-top:4px;font-size:12px;color:#cbd5e1">${escapeHtml(j.step)}</div></td>
            <td>${spcCell}</td>
            <td>${j.result ? `<button class="mini-btn" onclick="toggleRaw(${j.id})">JSON</button>` : ''}${rawHtml}</td>
          </tr>
        `;
      }).join('');
    }

    async function fetchJobs() {
      try {
        const res = await fetch('/api/jobs');
        const data = await res.json();
        latestJobs = data.jobs || [];
        renderJobs();
      } catch (e) {}
    }

    setInterval(fetchJobs, 1500);
    fetchJobs();
  </script>
</body>
</html>
"""


def _extract_cookie_field(result, field_name):
    """Lấy spc_st hoặc spc_f từ kết quả login hoặc login_ivs."""
    if not isinstance(result, dict):
        return None
    for key in ("login_ivs", "login"):
        part = result.get(key)
        if isinstance(part, dict) and part.get(field_name):
            return part[field_name]
    return None


def _extract_error_msg(result):
    """Tóm tắt thông báo lỗi từ phản hồi Shopee nếu có."""
    if not isinstance(result, dict):
        return None
    for key in ("login_ivs", "token_verify", "email_verify", "ivs_methods", "login"):
        part = result.get(key)
        if isinstance(part, dict):
            data = part.get("data")
            if isinstance(data, dict):
                if data.get("error_msg"):
                    return data["error_msg"]
                err_code = data.get("error")
                if err_code not in (None, 0):
                    if err_code == 2 and key == "login":
                        return "Sai mật khẩu (error=2)"
                    return f"Shopee error={err_code}"
            if part.get("message"):
                return part["message"]
    return None


def _run_batch_worker(job_ids, already_hashed, poll_timeout, threads=3):
    """Chạy đa luồng các job trong batch, mỗi tài khoản dùng 1 Chrome sạch riêng."""
    def _process_one(jid):
        if stop_event.is_set():
            with jobs_lock:
                rem = next((j for j in jobs_store if j["id"] == jid), None)
                if rem and rem["status"] == "queued":
                    rem["status"] = "stopped"
                    rem["step"] = "Đã dừng"
                    rem["message"] = "Người dùng đã dừng"
            return
        with jobs_lock:
            job = next((j for j in jobs_store if j["id"] == jid), None)
            if not job or job["status"] != "queued":
                return
            job["status"] = "running"
            job["step"] = "Đang khởi tạo..."
            username = job["username"]
            password = job["_password"]
            email_user = job.get("email_user")
            email_password = job.get("_email_password")
            proxy = job["proxy"]

        def _update_step(msg, target_id=jid):
            with jobs_lock:
                target = next((j for j in jobs_store if j["id"] == target_id), None)
                if target:
                    target["step"] = msg

        try:
            res = run_flow(
                username=username,
                password=password,
                already_hashed=already_hashed,
                poll_timeout=poll_timeout,
                proxy=proxy,
                email_user=email_user,
                email_password=email_password,
                on_progress=_update_step,
            )
            spc_st = _extract_cookie_field(res, "spc_st")
            spc_f = _extract_cookie_field(res, "spc_f")
            err_msg = _extract_error_msg(res)
            with jobs_lock:
                target = next((j for j in jobs_store if j["id"] == jid), None)
                if target:
                    target["result"] = res
                    target["spc_st"] = spc_st
                    target["spc_f"] = spc_f
                    target["message"] = "Đăng nhập thành công" if spc_st else (err_msg or "Chưa lấy được SPC_ST")
                    target["status"] = "done" if spc_st else "error"
                    target["step"] = "Hoàn tất"
        except Exception as e:
            with jobs_lock:
                target = next((j for j in jobs_store if j["id"] == jid), None)
                if target:
                    target["status"] = "error"
                    target["step"] = "Lỗi"
                    target["message"] = str(e)

    max_workers = max(1, min(10, int(threads or 1)))
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(_process_one, jid) for jid in job_ids]
        for fut in futures:
            try:
                fut.result()
            except Exception:
                pass


@app.route("/")
def dashboard_index():
    return render_template_string(DASHBOARD_HTML)


@app.route("/api/jobs", methods=["GET"])
def api_jobs():
    with jobs_lock:
        safe_jobs = [
            {
                **{k: v for k, v in j.items() if k not in ("_password", "_email_password")},
                "password": j.get("_password", ""),
            }
            for j in jobs_store
        ]
    return jsonify({"jobs": safe_jobs})


@app.route("/api/start", methods=["POST"])
def api_start():
    global job_counter
    data = request.get_json(silent=True) or {}
    accounts = data.get("accounts") or []
    already_hashed = bool(data.get("already_hashed", False))
    poll_timeout = int(data.get("poll_timeout", 120))
    threads = max(1, min(10, int(data.get("threads", 3))))

    if not accounts:
        return jsonify({"error": "Danh sách tài khoản trống"}), 400

    created_ids = []
    with jobs_lock:
        for acc in accounts:
            u = str(acc.get("username", "")).strip()
            p = str(acc.get("password", "")).strip()
            eu = str(acc.get("email_user", "") or "").strip() or None
            ep = str(acc.get("email_password", "") or "").strip() or None
            px = str(acc.get("proxy", "") or "").strip() or None
            if not u or not p:
                continue
            job_counter += 1
            jobs_store.append({
                "id": job_counter,
                "username": u,
                "_password": p,
                "email_user": eu,
                "_email_password": ep,
                "proxy": px,
                "status": "queued",
                "step": "Đang chờ lượt...",
                "spc_st": None,
                "spc_f": None,
                "message": "",
                "result": None,
            })
            created_ids.append(job_counter)

    if not created_ids:
        return jsonify({"error": "Không có tài khoản hợp lệ"}), 400

    stop_event.clear()
    Thread(
        target=_run_batch_worker,
        args=(created_ids, already_hashed, poll_timeout, threads),
        daemon=True,
    ).start()
    return jsonify({"started": len(created_ids), "job_ids": created_ids})


@app.route("/api/stop", methods=["POST"])
def api_stop():
    stop_event.set()
    with jobs_lock:
        for j in jobs_store:
            if j["status"] == "queued":
                j["status"] = "stopped"
                j["step"] = "Đã dừng"
                j["message"] = "Người dùng đã dừng"
    return jsonify({"ok": True})


@app.route("/api/clear", methods=["POST"])
def api_clear():
    with jobs_lock:
        jobs_store[:] = [j for j in jobs_store if j["status"] in ("queued", "running")]
    return jsonify({"ok": True})


def parse_cli_args():
    """Phân tích tham số CLI; mặc định mở Web Dashboard nếu không truyền -u/--u-token/--cli."""
    parser = argparse.ArgumentParser(description="Shopee Login & IVS Web Dashboard / CLI")
    parser.add_argument("--cli", action="store_true", help="Chạy chế độ nhập trên terminal thay vì Web")
    parser.add_argument("--port", type=int, default=2009, help="Cổng Web Dashboard (mặc định: 2009)")
    parser.add_argument("-u", "--username", help="Tài khoản / SĐT / Email Shopee")
    parser.add_argument("-p", "--password", help="Mật khẩu Shopee")
    parser.add_argument(
        "--hashed",
        action="store_true",
        help="Đánh dấu nếu mật khẩu truyền vào đã là hash SHA-256(MD5)",
    )
    parser.add_argument(
        "--u-token",
        help="Chạy từ bước IVS với u_token có sẵn (bỏ qua login nếu không truyền -u/-p)",
    )
    parser.add_argument(
        "--poll-timeout",
        type=int,
        default=120,
        help="Thời gian tối đa (giây) chờ xác minh email qua get_status (mặc định: 120)",
    )
    parser.add_argument(
        "--proxy",
        help="Proxy (ip:port, http://ip:port, socks5://ip:port, user:pass@ip:port, hoặc ip:port:user:pass)",
    )
    parser.add_argument(
        "--email-account",
        help="Tài khoản email cheapluxurymail dạng tk|mk để tự động xác minh",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_cli_args()
    if args.cli or args.username or args.password is not None or args.u_token:
        email_u, email_p = parse_pair(args.email_account)
        if args.u_token and not args.username and args.password is None:
            run_flow(
                u_token=args.u_token,
                poll_timeout=args.poll_timeout,
                proxy=args.proxy,
                email_user=email_u,
                email_password=email_p,
            )
        else:
            if args.username and "|" in args.username and args.password is None:
                parts = [x.strip() for x in args.username.split("|")]
                user, pwd = parts[0], parts[1]
                if len(parts) >= 3 and not email_u:
                    email_u, email_p = user, parts[2]
            else:
                user = (args.username or input("Nhập tài khoản (email_shopee|mk_shopee|mk_email hoặc tk): ")).strip()
                if "|" in user and args.password is None:
                    parts = [x.strip() for x in user.split("|")]
                    user, pwd = parts[0], parts[1]
                    if len(parts) >= 3 and not email_u:
                        email_u, email_p = user, parts[2]
                else:
                    pwd = args.password if args.password is not None else input("Nhập mật khẩu Shopee: ").strip()
            if not email_u and not args.email_account and args.cli:
                email_u, email_p = parse_pair(input("Nhập email cheapluxurymail (tk|mk, Enter để bỏ qua): ").strip())
            px = args.proxy if args.proxy is not None else (input("Nhập proxy (Enter để bỏ qua): ").strip() if args.cli else "")
            if not user or not pwd:
                raise ValueError("Tài khoản và mật khẩu không được để trống.")
            run_flow(
                username=user,
                password=pwd,
                already_hashed=args.hashed,
                u_token=args.u_token,
                poll_timeout=args.poll_timeout,
                proxy=px or None,
                email_user=email_u,
                email_password=email_p,
            )
    else:
        print(f"🌐 Shopee Login & IVS Dashboard: http://127.0.0.1:{args.port}")
        app.run(host="0.0.0.0", port=args.port, threaded=True, use_reloader=False)
