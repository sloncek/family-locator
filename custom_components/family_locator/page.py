"""The setup page a family member opens from their setup link."""

from __future__ import annotations

import html
import json
from typing import Any

from .i18n import tr

IOS_STORE = "https://apps.apple.com/app/owntracks/id692424691"
ANDROID_STORE = "https://play.google.com/store/apps/details?id=org.owntracks.android"

CSS = """
*{box-sizing:border-box}body{margin:0;font-family:-apple-system,system-ui,Segoe UI,Roboto,sans-serif;
background:#0f1720;color:#e8eef5;line-height:1.45}
.wrap{max-width:520px;margin:0 auto;padding:28px 20px 48px}
h1{font-size:26px;margin:6px 0 4px}.sub{color:#9fb0c3;margin:0 0 22px}
.logo{width:54px;height:54px;border-radius:16px;background:linear-gradient(135deg,#3b82f6,#22c55e);
display:flex;align-items:center;justify-content:center;font-size:28px}
.step{background:#17212c;border:1px solid #243344;border-radius:16px;padding:16px 16px 18px;margin:14px 0}
.num{display:inline-flex;width:26px;height:26px;border-radius:50%;background:#3b82f6;color:#fff;
font-weight:700;align-items:center;justify-content:center;margin-right:8px;font-size:14px}
.step h2{font-size:18px;margin:0 0 8px;display:flex;align-items:center}
.btn{display:block;text-align:center;padding:15px;border-radius:12px;background:#3b82f6;color:#fff;
font-weight:700;text-decoration:none;font-size:17px;margin-top:10px}
.btn.alt{background:#243344}.btn.go{background:#22c55e;font-size:19px}
ul{margin:6px 0 0;padding-left:20px}li{margin:6px 0}b{color:#fff}
.note{color:#9fb0c3;font-size:14px;margin-top:8px}
.tabs{display:flex;gap:8px;margin-bottom:8px}.tabs button{flex:1;padding:10px;border-radius:10px;border:1px solid #243344;
background:#0f1720;color:#9fb0c3;font-weight:600}.tabs button.on{background:#243344;color:#fff}
.hide{display:none}
"""

ANDROID_PERMS = (
    "When asked about location, choose <b>Allow all the time</b> and keep <b>Use precise location</b> on.",
    "Allow <b>notifications</b> (Android needs this to keep tracking in the background).",
    "Settings &rarr; Apps &rarr; OwnTracks &rarr; Battery &rarr; <b>Unrestricted</b>.",
    "Don't want the OwnTracks notification showing all the time? Settings &rarr; Apps &rarr; OwnTracks &rarr; Notifications &rarr; turn off <b>Ongoing</b> (and <b>Errors</b> if you like). Tracking keeps running.",
    "Done. You never need to open OwnTracks again.",
)

IOS_PERMS = (
    "Settings &rarr; OwnTracks &rarr; Location &rarr; <b>Always</b>, and turn <b>Precise Location</b> on.",
    "Settings &rarr; OwnTracks &rarr; <b>Background App Refresh</b> on.",
    "<b>Don't swipe OwnTracks closed</b> in the app switcher, or iPhone stops waking it.",
    "Low Power Mode slows updates down.",
    "In the <b>Home Assistant</b> app's notification settings, allow <b>Critical Alerts</b> so a crash check can sound even on silent.",
    "Done. You never need to open OwnTracks again.",
)


def _list(items: tuple[str, ...], lang: str) -> str:
    return "<ul>" + "".join(f"<li>{tr(i, lang)}</li>" for i in items) + "</ul>"


def render_page(
    member: dict[str, Any] | None, link: str | None, user_agent: str, cfg: dict[str, Any] | None = None, lang: str = "en",
    findmy_url: str | None = None,
) -> str:
    T = lambda text, **v: tr(text, lang, **v)
    if member is None or link is None:
        body = f"""
<div class="logo">📍</div><h1>{T("This link has expired")}</h1>
<p class="sub">{T("Setup links work once and expire after a day. Ask the person who sent it for a new one.")}</p>"""
        return _doc("Family Locator", body, lang)

    ios = any(k in user_agent for k in ("iPhone", "iPad", "iPod"))
    name = html.escape(member["name"].split(" ")[0])
    body = f"""
<div class="logo">📍</div>
<h1>{T("Hi {name}! Join Family Locator", name=name)}</h1>
<p class="sub">{T("Two minutes, one time. After this, your phone shares its location with your family automatically.")}</p>

<div class="step"><h2><span class="num">1</span>{T("Install OwnTracks")}</h2>
<div>{T("It's a free, private location app. Install it, open it once, then come back to this page.")}</div>
<a class="btn {'alt' if not ios else ''}" href="{IOS_STORE}">{T("Get it on the App Store (iPhone)")}</a>
<a class="btn {'alt' if ios else ''}" href="{ANDROID_STORE}">{T("Get it on Google Play (Android)")}</a>
</div>

<div class="step"><h2><span class="num">2</span>{T("Connect")}</h2>
<div class="tabs"><button id="tca" class="{'' if ios else 'on'}" onclick="sc('a')">Android</button>
<button id="tci" class="{'on' if ios else ''}" onclick="sc('i')">iPhone</button></div>
<div id="ca" class="{'hide' if ios else ''}">{T("<b>First:</b> in OwnTracks open &#9776; &rarr; Preferences &rarr; Remote Control and turn on <b>Allow external configuration</b> (tap Enable). You can turn it back off once your phone is connected.")}</div>
<div id="ci" class="{'' if ios else 'hide'}">{T("<b>First:</b> in OwnTracks tap the <b>&#9432;</b> button on the map, then <b>Settings</b> &rarr; <b>Remote Control</b> and turn on <b>Allow external configuration</b> (tap <b>Continue</b>). Without this, OwnTracks says &ldquo;URI or file configuration not allowed&rdquo;. You can turn it back off once your phone is connected.")}<br><br>{T("Still not allowed? Newer OwnTracks for iPhone (26.2.3 and later) turns this off again after an update. Check it is still on, and if you also see <b>Remote configuration</b> there, turn that on too. Then open the setup link again.")}
<div class="note">{T("If OwnTracks says &ldquo;You need to setup your own OwnTracks server&rdquo;, just tap <b>Continue</b>. Your family's Home Assistant is the server, and the button below sets it up.")}</div></div>
<div style="margin-top:10px">{T("Then come back here and tap the button. OwnTracks opens and sets itself up. If it asks to import a configuration, tap <b>Import</b> / <b>OK</b>.")}</div>
<a class="btn go" id="go" aria-disabled="true">{T("Connect my phone")}</a>
<div class="note" id="lock" style="display:none">&#128274; {T("Your location will be encrypted on your phone, so only your family's Home Assistant can read it.")}</div>
<div class="note">{T("This link is just for you. It stops working once your phone connects.")}</div>
</div>

<div class="step"><h2><span class="num">3</span>{T("Allow location")}</h2>
<div class="tabs"><button id="ta" class="{'' if ios else 'on'}" onclick="sh('a')">Android</button>
<button id="ti" class="{'on' if ios else ''}" onclick="sh('i')">iPhone</button></div>
<div id="pa" class="{'hide' if ios else ''}">{_list(ANDROID_PERMS, lang)}</div>
<div id="pi" class="{'' if ios else 'hide'}">{_list(IOS_PERMS, lang)}</div>
</div>
{_findmy_step(findmy_url, ios, T)}
<script>function sh(w){{for(const k of ['a','i']){{document.getElementById('p'+k).classList.toggle('hide',k!==w);
document.getElementById('t'+k).classList.toggle('on',k===w)}}}}
function sc(w){{for(const k of ['a','i']){{document.getElementById('c'+k).classList.toggle('hide',k!==w);
document.getElementById('tc'+k).classList.toggle('on',k===w)}}}}</script>
"""
    if cfg is not None:
        # The encryption key is in this page's #fragment, which never leaves the browser.
        # Add it to the OwnTracks settings here, on the phone.
        cfg_js = json.dumps(cfg, separators=(",", ":")).replace("</", "<\\/")
        body += (
            "<script>(function(){var k=new URLSearchParams(location.hash.slice(1)).get('k');"
            f"var c={cfg_js};if(!k || !/^[A-Za-z0-9]{{32}}$/.test(k)){{document.getElementById('go').textContent='Incomplete setup link: ask for a new link';return;}}c.encryptionKey=k;"
            "var b=btoa(unescape(encodeURIComponent(JSON.stringify(c))));"
            "document.getElementById('go').href='owntracks:///config?inline='+encodeURIComponent(b);"
            "document.getElementById('go').removeAttribute('aria-disabled');"
            "document.getElementById('lock').style.display='block';})();</script>"
        )
    return _doc(T("Join Family Locator"), body, lang)


def _findmy_step(url: str | None, ios: bool, T) -> str:
    """Optional step 4: Find My as a backup, for iPhones."""
    if not url:
        return ""
    return f"""
<div class="step"><h2><span class="num">4</span>{T("Backup for iPhone: Find My (optional)")}</h2>
<div>{T("If OwnTracks ever gets closed, your family can still see roughly where you are through Apple's Find My. You sign in to your own Apple Account. The password passes through Home Assistant for sign-in; the administrator and any HTTPS-terminating proxy must be trusted with it.")}</div>
<a class="btn {'' if ios else 'alt'}" href="{html.escape(url, quote=True)}">{T("Set up Find My backup")}</a>
<div class="note">{T("No iPhone, or rather not? Just skip this step.")}</div>
</div>"""


FM_CSS = """
label{display:block;font-weight:600;margin:12px 0 4px}
label.keep{display:flex;gap:10px;align-items:flex-start;margin:14px 0 4px;font-weight:400;font-size:14px;line-height:1.4;color:#c5d6e6;cursor:pointer}
label.keep input{width:22px;height:22px;margin:2px 0 0;flex:none;accent-color:#4fd1ff}
input[type=email],input[type=password],input[type=text]{width:100%;padding:13px;border-radius:10px;border:1px solid #2c3d50;
background:#0f1720;color:#e8eef5;font-size:17px}
button.btn{width:100%;border:0;cursor:pointer}
.err{color:#ff8a8a;margin-top:10px;min-height:1em}.ok{color:#7ee2a8}
.dev{display:flex;gap:10px;align-items:center;padding:12px;border:1px solid #2c3d50;border-radius:12px;margin:8px 0;cursor:pointer}
.dev input{width:20px;height:20px}
.code{letter-spacing:.4em;text-align:center;font-size:24px!important}
"""


def render_findmy_page(member: dict[str, Any] | None, mode: str | None, lang: str = "en") -> str:
    """The page where someone signs in to their own Apple Account so Find My can locate their iPhone."""
    T = lambda text, **v: tr(text, lang, **v)
    if member is None:
        body = f"""
<div class="logo">📍</div><h1>{T("This link has expired")}</h1>
<p class="sub">{T("Setup links work once and expire after a day. Ask the person who sent it for a new one.")}</p>"""
        return _doc("Family Locator", body, lang)
    name = html.escape(member["name"].split(" ")[0])
    what = (T("Find My will be how your family sees you on the map. You don't need to install anything.") if mode == "only"
            else T("Find My is a backup: when OwnTracks is running, it's used. If OwnTracks gets closed, Find My keeps you on the map and you get a reminder to open it again."))
    body = f"""
<div class="logo">📍</div>
<h1>{T("Hi {name}! Connect Find My", name=name)}</h1>
<p class="sub">{what}</p>

<div class="step" id="s-signin"><h2><span class="num">1</span>{T("Sign in to your Apple Account")}</h2>
<div>{T("Use the Apple Account on your iPhone. Your password passes through your family's Home Assistant for sign-in. The integration does not intentionally store it as member data, but the administrator and any HTTPS-terminating proxy must be trusted with it; secure erasure from memory cannot be guaranteed.")}</div>
<label for="aid">{T("Apple Account email")}</label><input id="aid" type="email" autocomplete="username" autocapitalize="off" spellcheck="false">
<label for="pw">{T("Password")}</label><input id="pw" type="password" autocomplete="current-password">
<button class="btn go" id="b-signin">{T("Sign in")}</button>
<div class="err" id="e-signin"></div>
</div>

<div class="step hide" id="s-code"><h2><span class="num">2</span>{T("Enter Apple's code")}</h2>
<div>{T("Apple sent a 6-digit code to your iPhone (or by text message). Tap Allow if your iPhone asks, then type the code here.")}</div>
<label for="code">{T("Code")}</label><input id="code" class="code" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="6">
<button class="btn go" id="b-code">{T("Continue")}</button>
<button class="btn alt" id="b-resend">{T("Send a new code")}</button>
<div class="err" id="e-code"></div>
</div>

<div class="step hide" id="s-pick"><h2><span class="num">3</span>{T("Pick your iPhone")}</h2>
<div>{T("Family Locator requests locations only for the device you pick. Apple's session remains account-scoped, so someone with access to Home Assistant's stored session may have broader access.")}</div>
<div id="devs"></div>
<button class="btn go" id="b-pick">{T("Use this device")}</button>
<div class="err" id="e-pick"></div>
</div>

<div class="step hide" id="s-done"><h2>✅ {T("Done")}</h2><div class="ok" id="m-done"></div>
<div class="note">{T("To stop it locally, ask whoever runs your family's Home Assistant. Changing your Apple Account password may revoke Apple's session; verify this in Apple's account controls.")}</div></div>

<div class="note">&#128274; {T("Find My locations are less exact than OwnTracks and have no crash check. Home Assistant keeps Apple's account-scoped sign-in session so it can request the selected device's location.")}</div>
<script>
(function(){{
const $=id=>document.getElementById(id);
function show(s){{for(const k of ['signin','code','pick','done'])$('s-'+k).classList.toggle('hide',k!==s);}}
async function post(data,btn,err){{
  btn.disabled=true;const old=btn.textContent;btn.textContent='…';$(err).textContent='';
  try{{const r=await fetch(location.href,{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify(data),cache:'no-store',credentials:'omit'}});
    const j=await r.json();handle(j,err);}}
  catch(e){{$(err).textContent={T("Couldn't reach your family's Home Assistant. Check your connection and try again.")!r};}}
  finally{{btn.disabled=false;btn.textContent=old;}}
}}
function handle(j,err){{
  if(j.state==='code'){{show('code');$('e-code').textContent=j.msg||'';$('code').focus();}}
  else if(j.state==='pick'){{show('pick');const d=$('devs');d.innerHTML='';
    (j.devices||[]).forEach((v,i)=>{{const l=document.createElement('label');l.className='dev';
      const r=document.createElement('input');r.type='radio';r.name='dev';r.value=v.id;if(i===0)r.checked=true;
      const t=document.createElement('span');t.textContent=v.name+(v.model&&v.model!==v.name?' ('+v.model+')':'');
      l.appendChild(r);l.appendChild(t);d.appendChild(l);}});$('e-pick').textContent=j.msg||'';}}
  else if(j.state==='done'){{show('done');$('m-done').textContent=j.msg||'';}}
  else if(j.state==='signin'){{show('signin');$('e-signin').textContent=j.msg||'';}}
  else{{$(err).textContent=j.msg||'';}}
}}
$('b-signin').onclick=()=>{{const p=$('pw').value;$('pw').value='';post({{step:'signin',apple_id:$('aid').value,password:p}},$('b-signin'),'e-signin');}};
$('b-code').onclick=()=>post({{step:'code',code:$('code').value}},$('b-code'),'e-code');
$('b-resend').onclick=()=>post({{step:'resend'}},$('b-resend'),'e-code');
$('b-pick').onclick=()=>{{const r=document.querySelector('input[name=dev]:checked');post({{step:'pick',device:r?r.value:''}},$('b-pick'),'e-pick');}};
}})();
</script>"""
    return _doc(T("Connect Find My"), body, lang, FM_CSS)


def _doc(title: str, body: str, lang: str = "en", extra_css: str = "") -> str:
    return (
        f"<!DOCTYPE html><html lang='{html.escape(lang)}'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<meta name='robots' content='noindex'>"
        f"<title>{html.escape(title)}</title><style>{CSS}{extra_css}</style></head>"
        f"<body><div class='wrap'>{body}</div></body></html>"
    )
