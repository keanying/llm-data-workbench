"""字段手册 → 单个 HTML 文件：不连工作台、不连外网，双击就能看（七个数据集的样例 JSON、字段解释、引用连线、样例图都打包在里面）。

    python run.py field-guide                       # 写到 docs/字段手册.html
    python run.py field-guide -o 字段手册.html        # 写到别处

页面代码直接取工作台「字段手册」页（web/app.js 里的 FieldGuidePage、web/app.css 里的字段手册样式），
界面组件换成几个轻量替身，所以和工作台里看到的一致；样例或字段说明改了，重新生成一次即可。
"""
import argparse
import base64
import json
import mimetypes
from pathlib import Path

from workbench.config import ROOT
from workbench.services.labeling import field_guide

WEB = ROOT / "workbench" / "web"
OUT = ROOT / "docs" / "字段手册.html"
JS_BEGIN = "  // ------------------------------------------------------------ 字段手册"
JS_END = "  const PAGES = {"
CSS_BEGIN = "/* ---------------- 字段手册"
CSS_END = "/* AI 标注任务"


def _between(text, begin, end, what):
    i = text.find(begin)
    j = text.find(end, i + 1)
    if i < 0 or j < 0:
        raise RuntimeError(f"{what} 里找不到字段手册那一段（{begin!r} … {end!r}），页面代码结构改了，要同步改 field_guide_html.py")
    return text[i:j]


def data():
    """字段手册数据，样例图换成内嵌的 data URI。"""
    d = field_guide.build()
    imgs = {}
    for url, f in field_guide.IMAGES.items():
        p = field_guide.IMG_DIR / f
        if p.is_file():
            mime = mimetypes.guess_type(p.name)[0] or "image/jpeg"
            imgs[url] = f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode()
    return {**d, "images": imgs}


SHIM = r"""
  const { useState, useEffect, useRef } = React;
  window.FG_STANDALONE = true;
  const html = htm.bind(React.createElement);
  const DATA = JSON.parse(document.getElementById('fg-data').textContent);
  const api = () => Promise.resolve(DATA);
  const parseQ = () => Object.fromEntries(new URLSearchParams(location.hash.replace(/^#\??/, '')));
  const go = (_page, q) => { location.hash = new URLSearchParams(Object.entries(q || {}).filter(([, v]) => v)).toString(); };
  function Card({ title, sub, help, extra, children, className = '', bodyClass = '', style }) {
    return html`<div className=${'card ' + className} style=${style}>
      ${(title || extra) && html`<div className="hd"><h3>${title}</h3>${help && html`<span className="help" title=${help}>ⓘ</span>`}${sub && html`<span className="sub">${sub}</span>`}<span className="grow"></span>${extra}</div>`}
      <div className=${'bd ' + bodyClass}>${children}</div>
    </div>`;
  }
  function RadioGroup({ value, onChange, children }) {
    return html`<div className="rg">${React.Children.map(children, (c) => c && React.cloneElement(c, { on: c.props.value === value, pick: () => onChange({ target: { value: c.props.value } }) }))}</div>`;
  }
  const Radio = ({ on, pick, children }) => html`<button type="button" className=${on ? 'on' : ''} onClick=${pick}>${children}</button>`;
  const Select = ({ value, optionList, onChange, style }) => html`<select className="sel" value=${value} style=${style} onChange=${(e) => onChange(e.target.value)}>
    ${optionList.map((o) => html`<option key=${o.value} value=${o.value}>${o.label}</option>`)}</select>`;
  const Checkbox = ({ checked, onChange }) => html`<input type="checkbox" checked=${checked} onChange=${onChange} />`;
  const Banner = ({ description }) => html`<div className="banner">${description}</div>`;
  const Spin = () => html`<div className="muted">加载中…</div>`;
"""

APP = r"""
  function App() {
    const [q, setQ] = useState(parseQ());
    useEffect(() => { const f = () => setQ(parseQ()); window.addEventListener('hashchange', f); return () => window.removeEventListener('hashchange', f); }, []);
    return html`<${FieldGuidePage} query=${q} />`;
  }
  ReactDOM.createRoot(document.getElementById('root')).render(html`<${App} />`);
"""

BASE_CSS = """
body { --font: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "HarmonyOS Sans SC", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif;
  --ink: #18181b; --ink-2: #52525b; --ink-3: #8a8a99; --line: #efeff3; --soft: #f6f6f8; --semi-color-primary: #6c4dff; }
html, body, #root { height: 100%; margin: 0; }
body { color: var(--ink); font: 14px/1.5 var(--font); background: #efedea; -webkit-font-smoothing: antialiased; }
#root { box-sizing: border-box; padding: 14px; }
a { color: #6c4dff; }
.page { height: 100%; display: flex; flex-direction: column; gap: 14px; min-height: 0; }
.fill { flex: 1; min-height: 0; }
.row2 { display: grid; gap: 14px; min-height: 0; }
.card { background: #fff; border: 1px solid var(--line); border-radius: 18px; display: flex; flex-direction: column; min-height: 0; overflow: hidden; }
.card > .hd { display: flex; align-items: center; gap: 10px; padding: 14px 18px 10px; min-height: 32px; flex-wrap: wrap; }
.card > .hd h3 { font-size: 15px; font-weight: 650; margin: 0; white-space: nowrap; flex: none; }
.card > .hd .sub { color: var(--ink-3); font-size: 12px; white-space: nowrap; padding: 1px 8px; border-radius: 10px; background: var(--soft); }
.card > .hd .grow { flex: 1; }
.card > .bd { padding: 6px 18px 16px; min-height: 0; }
.card > .bd.flush { padding: 0; flex: 1; display: flex; flex-direction: column; min-height: 0; }
.help { color: #b4b4bf; cursor: help; margin-left: -4px; }
.sm { font-size: 12px; } .muted { color: var(--ink-3); }
.ell { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
.rg { display: inline-flex; flex-wrap: wrap; gap: 2px; background: var(--soft); border-radius: 10px; padding: 3px; }
.rg button { border: 0; background: transparent; padding: 5px 12px; border-radius: 8px; font: 500 13px var(--font); color: var(--ink-2); cursor: pointer; }
.rg button.on { background: #fff; color: #6c4dff; box-shadow: 0 1px 2px rgba(0, 0, 0, .08); }
.sel { height: 32px; border: 0; border-radius: 8px; background: var(--soft); padding: 0 10px; font: 13px var(--font); color: var(--ink); }
.banner { padding: 12px 16px; border-radius: 10px; background: #fef2f2; color: #b91c1c; }
.fg-legend input { margin: 0; accent-color: #6c4dff; }
@media (max-width: 900px) { .row2 { grid-template-columns: minmax(0, 1fr) !important; } .fg .fg-stages { grid-template-columns: 1fr 1fr !important; } }
"""


def render():
    js = (WEB / "app.js").read_text(encoding="utf-8")
    css = (WEB / "app.css").read_text(encoding="utf-8")
    page = _between(js, JS_BEGIN, JS_END, "web/app.js")
    style = _between(css, CSS_BEGIN, CSS_END, "web/app.css")
    vendor = WEB / "vendor"
    libs = "\n".join((vendor / f).read_text(encoding="utf-8") for f in ("react.production.min.js", "react-dom.production.min.js", "htm.umd.js"))
    payload = json.dumps(data(), ensure_ascii=False).replace("</", "<\\/")  # 不让样例文字提前结束 <script>
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>字段手册 · ai-label 多模态思维链</title>
<style>{BASE_CSS}
{style}</style>
</head>
<body>
<div id="root"></div>
<script type="application/json" id="fg-data">{payload}</script>
<script>{libs}</script>
<script>
(function () {{{SHIM}
{page}
{APP}
}})();
</script>
</body>
</html>
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-o", "--out", default=str(OUT), help=f"输出文件（默认 {OUT.relative_to(ROOT)}）")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    text = render()
    out.write_text(text, encoding="utf-8")
    print(f"字段手册已写到 {out}（{len(text.encode()) / 1024:,.0f} KB，双击用浏览器打开，不需要网络）")
    return 0
