/* 景区 POI 数据工作台（React + Semi Design 本地副本 + htm，无需构建）。
 * 每个页面固定一屏：表格 / 图片在各自区域内滚动，滚到底自动加载下一页。 */
(() => {
  const { useState, useEffect, useRef, useCallback } = React;
  const html = htm.bind(React.createElement);
  const {
    Layout, Nav, Button, Table, Tag, Progress, Select, Input, InputNumber, Checkbox, Switch, SideSheet, ImagePreview,
    Toast, Modal, Dropdown, Avatar, Badge, Typography, Descriptions, Tooltip, Popover, Empty, Banner, Spin,
    RadioGroup, Radio, DatePicker, Tabs, TabPane,
  } = SemiUI;
  const { Text } = Typography;
  const Ic = SemiIcons;

  // ------------------------------------------------------------ 工具
  const fmt = (n) => (n == null || n === '' ? '—' : Number(n).toLocaleString('zh-CN'));
  const pct = (a, b) => (b ? Math.round((a / b) * 1000) / 10 : 0);
  const shortCity = (c) => (c || '').replace(/市$/, '');
  const qs = (o) => Object.entries(o || {}).filter(([, v]) => v !== '' && v != null && v !== false)
    .map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&');
  async function errText(r) {
    try { const j = await r.json(); return typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail || j); } catch (e) { return `${r.status} ${r.statusText}`; }
  }
  async function api(path) { const r = await fetch(path); if (!r.ok) throw new Error(await errText(r)); return r.json(); }
  async function post(path, body) {
    const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
    if (!r.ok) throw new Error(await errText(r));
    return r.json();
  }
  const go = (path, q) => { const s = qs(q); location.hash = `#/${path}${s ? '?' + s : ''}`; };

  function useHash() {
    const parse = () => {
      const h = location.hash.replace(/^#\/?/, '');
      const [p, q = ''] = h.split('?');
      return { path: p || 'overview', query: Object.fromEntries(new URLSearchParams(q)), raw: h };
    };
    const [st, set] = useState(parse);
    useEffect(() => { const f = () => set(parse()); window.addEventListener('hashchange', f); return () => window.removeEventListener('hashchange', f); }, []);
    return st;
  }

  /** 定时拉取（页面在后台时不拉）。deps 变化时立即重拉。 */
  function usePoll(fn, ms, deps = []) {
    const [data, setData] = useState(null);
    const ref = useRef(fn); ref.current = fn;
    const tick = useCallback(async () => { try { setData(await ref.current()); } catch (e) { /* 下次再试 */ } }, []);
    useEffect(() => {
      tick();
      if (!ms) return undefined;
      const t = setInterval(() => { if (!document.hidden) tick(); }, ms);
      return () => clearInterval(t);
    }, deps); // eslint-disable-line
    return [data, tick];
  }

  /** 分页自动加载：url 返回 {total, items}；params 变化时从头加载。 */
  function useInfinite(url, params, size = 50) {
    const [st, setSt] = useState({ items: [], total: null, loading: false, error: null });
    const cur = useRef(st); cur.current = st;
    const req = useRef(0); const busy = useRef(false);
    const key = `${url}?${qs(params)}`;
    const load = useCallback(async (reset) => {
      if (busy.current && !reset) return;
      const base = reset ? { items: [], total: null } : cur.current;
      if (!reset && base.total != null && base.items.length >= base.total) return;
      const id = ++req.current; busy.current = true;
      setSt((s) => ({ ...(reset ? { items: [], total: null } : s), loading: true, error: null }));
      try {
        const r = await api(`${url}?${qs({ ...params, offset: base.items.length, limit: size })}`);
        if (id !== req.current) return;
        setSt((s) => ({ items: (reset ? [] : s.items).concat(r.items || []), total: r.total, loading: false, error: null }));
      } catch (e) {
        if (id === req.current) setSt((s) => ({ ...s, loading: false, error: e.message }));
      } finally {
        if (id === req.current) busy.current = false;
      }
    }, [key]); // eslint-disable-line
    useEffect(() => { load(true); }, [key]); // eslint-disable-line
    const hasMore = st.total == null || st.items.length < st.total;
    const remove = (pred) => setSt((s) => {  // 本地去掉（如删除后），不重新加载、不丢滚动位置
      const items = s.items.filter((x) => !pred(x));
      return { ...s, items, total: s.total == null ? null : Math.max(0, s.total - (s.items.length - items.length)) };
    });
    return { ...st, hasMore, loadMore: () => load(false), reload: () => load(true), remove };
  }

  function useHeight(ref) {
    const [h, setH] = useState(0);
    useEffect(() => {
      if (!ref.current) return undefined;
      const ro = new ResizeObserver(([e]) => setH(Math.floor(e.contentRect.height)));
      ro.observe(ref.current);
      return () => ro.disconnect();
    }, []); // eslint-disable-line
    return h;
  }

  const listFoot = (l, unit = '条') => (l.error ? html`<${Text} type="danger">${l.error}<//>`
    : l.loading ? '加载中…'
      : l.total == null ? ''
        : l.items.length >= l.total ? `共 ${fmt(l.total)} ${unit}，已全部加载`
          : `已加载 ${fmt(l.items.length)} / ${fmt(l.total)} ${unit}，滚到底部自动加载`);

  /** 固定区域表格：表头固定，表体在区域内滚动，滚到底自动加载。 */
  function InfiniteTable({ list, columns, rowKey, onRowClick, emptyText = '暂无数据', unit, rowSelection, rowClassName }) {
    const box = useRef(null);
    const h = useHeight(box);
    useEffect(() => {
      const body = box.current && box.current.querySelector('.semi-table-body');
      if (!body) return undefined;
      const f = () => { if (body.scrollTop + body.clientHeight >= body.scrollHeight - 160) list.loadMore(); };
      body.addEventListener('scroll', f);
      if (list.hasMore && !list.loading && list.items.length && body.scrollHeight <= body.clientHeight + 8) list.loadMore();
      return () => body.removeEventListener('scroll', f);
    });
    return html`<div className=${'table-fill' + (onRowClick ? ' clickable' : '')}>
      <div className="fill" ref=${box}>
        ${h > 0 && html`<${Table} size="small" columns=${columns} dataSource=${list.items} rowKey=${rowKey} pagination=${false}
          scroll=${{ y: Math.max(80, h - 41) }} loading=${list.loading && !list.items.length}
          onRow=${onRowClick ? (r) => ({ onClick: (e) => { if (!(e.target.closest && e.target.closest('.semi-checkbox, .semi-table-column-selection'))) onRowClick(r); }, className: rowClassName ? rowClassName(r) : undefined }) : undefined}
          rowSelection=${rowSelection} empty=${html`<${Empty} description=${list.error || emptyText} />`} />`}
      </div>
      <div className="table-foot">${listFoot(list, unit)}</div>
    </div>`;
  }

  function Help({ text }) {
    return html`<${Tooltip} content=${html`<div style=${{ maxWidth: 340, lineHeight: 1.7 }}>${text}</div>`}>
      <span className="help"><${Ic.IconInfoCircle} /></span><//>`;
  }
  function Field({ label, children }) {
    return html`<label className="f-l">${label}</label><div className="f-c">${children}</div>`;
  }
  function Card({ title, sub, help, extra, children, className = '', bodyClass = '', style }) {
    return html`<div className=${'card ' + className} style=${style}>
      ${(title || extra) && html`<div className="hd"><h3>${title}</h3>${help && html`<${Help} text=${help} />`}${sub && html`<span className="sub">${sub}</span>`}<span className="grow"></span>${extra}</div>`}
      <div className=${'bd ' + bodyClass}>${children}</div>
    </div>`;
  }

  function Stat({ icon, color, k, v, s }) {
    return html`<div className="stat"><div className=${'ic ' + color}>${icon}</div>
      <div style=${{ minWidth: 0 }}><div className="k">${k}</div><div className="v">${v}</div>${s && html`<div className="s">${s}</div>`}</div></div>`;
  }

  // ------------------------------------------------------------ 状态标签
  function scenicTag(x) {
    if (Number(x.approval) === 1) {
      if (/^AI审核/.test(x.note || '')) return html`<${Tooltip} content=${x.note}><${Tag} color="cyan" size="small">AI 通过<//><//>`;
      return /^自动审核/.test(x.note || '') ? html`<${Tag} color="green" size="small">自动通过<//>` : html`<${Tag} color="violet" size="small">人工通过<//>`;
    }
    if (x.status === 'skip') return html`<${Tag} color="orange" size="small">已跳过<//>`;
    return html`<${Tag} color="grey" size="small">待核对<//>`;
  }
  function collectTag(x) {
    if (!x.collect) return html`<${Text} type="quaternary">—<//>`;
    if (x.collect === 'done') return html`<${Tag} color="green" size="small">已采<//>`;
    if (x.collect === 'partial') return html`<${Tag} color="orange" size="small">部分 ${x.collect_n}/${x.pois.length}<//>`;
    return html`<${Tag} color="grey" size="small">未采<//>`;
  }
  const CRAWL_ST = { done: ['green', '完成'], empty: ['grey', '无图'], limited: ['orange', '疑似限流'], interrupted: ['blue', '中断待续'], partial: ['orange', '部分'], failed: ['red', '失败'], running: ['blue', '采集中'] };
  const crawlTag = (s) => { const [c, t] = CRAWL_ST[s] || ['grey', s || '—']; return html`<${Tag} color=${c} size="small">${t}<//>`; };
  const JOB_ST = { queued: ['grey', '排队中'], running: ['blue', '运行中'], done: ['green', '完成'], failed: ['red', '失败'], cancelled: ['grey', '已取消'], need_human: ['orange', '需要人工'] };
  const jobTag = (s) => { const [c, t] = JOB_ST[s] || ['grey', s]; return html`<${Tag} color=${c} size="small">${t}<//>`; };
  const STATUS_OPTS = [{ value: 'all', label: '全部状态' }, { value: 'todo', label: '待核对' }, { value: 'done', label: '已审核' },
    { value: 'auto', label: '自动通过' }, { value: 'ai', label: 'AI 通过（待复核）' }, { value: 'skip', label: '已跳过' }];

  function CitySelect({ value, onChange, cities, style }) {
    const opts = [{ value: '', label: '全部城市' }].concat((cities || []).filter((c) => c.city).map((c) => ({ value: c.city, label: shortCity(c.city) })));
    return html`<${Select} value=${value} onChange=${onChange} optionList=${opts} style=${style || { width: 130 }} filter />`;
  }

  // ------------------------------------------------------------ 采集状态（边核对边采集 + 正在采集的 POI）
  /** 边核对边采集的状态：[颜色, 短状态, 说明] */
  function followState(f) {
    if (!f || !f.enabled) return ['grey', '已关闭', '审核通过后不会自动采图片'];
    if (f.paused) return ['orange', '已暂停', f.message ? `原因：${f.message}` : '队列保留着，点「继续采集」接着采'];
    if (f.cool_until) {
      const left = Math.max(0, Math.round(f.cool_until - Date.now() / 1000));
      return ['orange', `冷却 ${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`, `${f.cool_reason || '疑似限流，暂停中'}；到时间自动继续，也可以点「继续」提前开始`];
    }
    if (f.current) return ['blue', '采集中', `正在采 ${f.current}`];
    if (f.pending) return ['blue', '排队中', `还有 ${f.pending} 个景区等着采`];
    return ['green', '空闲', '审核通过（含规则自动通过、AI 通过）的景区会自动开始采'];
  }
  async function skipPoi(source, refresh) {
    try {
      const r = await post('/api/crawl/skip', { source });
      if (r.skipped) Toast.success('已跳到下一个 POI'); else Toast.info('当前没有在采集的 POI');
    } catch (e) { Toast.error(e.message); }
    if (refresh) refresh();
  }
  async function setFollow(body, refresh) {
    try { await post('/api/follow', body); } catch (e) { Toast.error(e.message); }
    if (refresh) refresh();
  }

  function FollowControls({ follow, refresh }) {
    const f = follow || {};
    const [c, t, desc] = followState(f);
    const waiting = f.paused || !!f.cool_until;
    const toggle = () => setFollow(waiting ? { resume: true } : { pause: true }, refresh);
    const action = !f.enabled ? '' : waiting ? '继续' : '暂停';
    return html`<span className="fc">
      <${Switch} size="small" checked=${!!f.enabled} onChange=${(v) => setFollow({ enabled: v }, refresh)} />
      <b className="fc-name">边核对边采集</b>
      <${Help} text="打开后，核对页里审核通过（含规则自动通过、AI 审核完成）的景区会自动排进队列，服务在后台另一个标签页里打开它保留的携程 POI，翻点评、把图片写进 MySQL。数字是本次启动服务以来的累计，重启后从 0 开始。" />
      <${Tooltip} content=${f.enabled ? `${desc}；点击${action}采集` : desc}>
        <button className=${'fc-btn ' + c} disabled=${!f.enabled} onClick=${toggle}>
          <span className="st"><i></i>${t}</span>
          ${action && html`<span className="act">${waiting ? html`<${Ic.IconPlay} size="small" />` : html`<${Ic.IconPause} size="small" />`}${action}</span>`}
        </button>
      <//>
      <span className="fc-sep"></span>
      <span className="fc-chip"><em>队列</em><b>${fmt(f.pending || 0)}</b> 个景区</span>
      <${Tooltip} content="本次启动服务以来的累计，重启后从 0 开始"><span className="fc-chip"><em>本次已采</em><b>${fmt(f.done || 0)}</b> 个景区 · 新增 <b>${fmt(f.images || 0)}</b> 张图</span><//>
      ${f.failed ? html`<span className="fc-chip bad"><em>失败</em><b>${fmt(f.failed)}</b> 个景区</span>` : null}
      ${f.limited ? html`<${Tooltip} content="页面 / 接口没给数据，可能被携程限流；这些 POI 不算采过，之后会重采"><span className="fc-chip bad"><em>疑似限流</em><b>${fmt(f.limited)}</b> 个 POI</span><//>` : null}
    </span>`;
  }

  function CrawlNow({ active, refresh, empty = '当前没有在采集的 POI' }) {
    if (!active || !active.length) return html`<${Text} type="tertiary" size="small">${empty}<//>`;
    return active.map((a) => html`<div className="crawl-now" key=${a.source}>
      <div className="t">
        <${Tag} size="small" color=${a.source === 'follow' ? 'violet' : 'blue'}>${a.source === 'follow' ? '边核对边采集' : `任务 #${a.job_id}`}<//>
        <${Tooltip} content=${`${a.scenic_name} / ${a.poi_name}（poiId ${a.poi_id}）`}><b>${a.scenic_name} / ${a.poi_name}</b><//>
        ${a.poi_uri && html`<a href=${a.poi_uri} target="_blank" rel="noreferrer" title="打开携程页面"><${Ic.IconExternalOpen} size="small" /></a>`}
      </div>
      <${Progress} percent=${pct(a.pages, a.max_pages)} size="small" showInfo=${false} />
      <div className="m">
        <span>第 ${a.pages} / ${a.max_pages} 页</span><span>新增图片 ${fmt(a.images)}</span>
        <span>连续无新图 ${a.empty_run}${a.empty_limit ? ` / ${a.empty_limit} 页` : ''}</span><span className="grow"></span>
        <${Button} size="small" type="primary" theme="light" icon=${html`<${Ic.IconChevronRight} />`} iconPosition="right"
          onClick=${() => skipPoi(a.source, refresh)}>下一个 POI<//>
      </div>
    </div>`);
  }

  function LogBox({ lines, style }) {
    const ref = useRef(null);
    useEffect(() => { const el = ref.current; if (el && el.scrollHeight - el.scrollTop - el.clientHeight < 80) el.scrollTop = el.scrollHeight; });
    return html`<pre className="log" ref=${ref} style=${style}>${(lines || []).join('\n') || '暂无日志'}</pre>`;
  }

  // ------------------------------------------------------------ 总览
  const HERO_SVG = `<svg viewBox="0 0 420 300" xmlns="http://www.w3.org/2000/svg" width="100%" aria-hidden="true">
    <defs><linearGradient id="hq-hp" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#9c82ff"/><stop offset="1" stop-color="#6c4dff"/></linearGradient>
    <linearGradient id="hq-hc" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ffa477"/><stop offset="1" stop-color="#e0703a"/></linearGradient></defs>
    <ellipse cx="220" cy="276" rx="160" ry="13" fill="rgba(60,40,120,.10)"/>
    <g transform="translate(176 34) rotate(11)"><rect width="172" height="132" rx="14" fill="#fff"/><rect x="10" y="10" width="152" height="92" rx="9" fill="#ffe3d2"/>
      <path d="M22 94 l40-46 l28 31 l18-19 l44 34z" fill="#f2a27a"/><circle cx="128" cy="34" r="10" fill="#fff5d6"/><rect x="12" y="112" width="70" height="7" rx="3.5" fill="#f1eef0"/></g>
    <g transform="translate(66 72) rotate(-8)"><rect width="196" height="154" rx="16" fill="#fff"/><rect x="12" y="12" width="172" height="108" rx="10" fill="#e8e2ff"/>
      <path d="M26 112 l48-54 l33 37 l22-23 l51 40z" fill="#8b6cff"/><circle cx="148" cy="40" r="12" fill="#ffd36b"/><rect x="14" y="130" width="96" height="8" rx="4" fill="#efedf5"/></g>
    <g transform="translate(296 118)"><path d="M36 0a36 36 0 0 1 36 36c0 27-36 66-36 66S0 63 0 36A36 36 0 0 1 36 0z" fill="url(#hq-hc)"/><circle cx="36" cy="36" r="14" fill="#fff"/></g>
    <g transform="translate(36 196)"><rect x="18" y="-10" width="30" height="16" rx="5" fill="#17171c"/><rect width="100" height="66" rx="15" fill="#17171c"/>
      <circle cx="50" cy="33" r="21" fill="#34343c"/><circle cx="50" cy="33" r="13" fill="url(#hq-hp)"/><circle cx="83" cy="16" r="5" fill="#ffd36b"/></g>
    <circle cx="56" cy="44" r="6" fill="#fff" opacity=".85"/><circle cx="388" cy="70" r="4" fill="#fff" opacity=".9"/><circle cx="372" cy="246" r="5" fill="#8b6cff" opacity=".45"/>
  </svg>`;

  /** 审核完成度：已审核 / 已跳过 / 待核对，段与段之间留 2px 空隙 */
  function Donut({ parts, size = 128, stroke = 16 }) {
    const r = (size - stroke) / 2, C = 2 * Math.PI * r, total = parts.reduce((a, p) => a + p.v, 0) || 1;
    let start = 0;
    const segs = parts.filter((p) => p.v > 0).map((p) => {
      const len = (C * p.v) / total, gap = parts.filter((q) => q.v > 0).length > 1 ? 2 : 0;
      const seg = html`<circle key=${p.k} cx=${size / 2} cy=${size / 2} r=${r} fill="none" stroke=${p.c} strokeWidth=${stroke}
        strokeDasharray=${`${Math.max(len - gap, 0.5)} ${C}`} strokeDashoffset=${-start}><title>${p.k}：${fmt(p.v)}（${pct(p.v, total)}%）</title></circle>`;
      start += len;
      return seg;
    });
    return html`<svg className="donut" viewBox=${`0 0 ${size} ${size}`} style=${{ transform: 'rotate(-90deg)' }}>
      <circle cx=${size / 2} cy=${size / 2} r=${r} fill="none" stroke="#f4f4f6" strokeWidth=${stroke} />${segs}</svg>`;
  }

  function Overview({ follow, refreshFollow }) {
    const [ov] = usePoll(() => api('/api/overview'), 15000);
    const [jobs] = usePoll(() => api('/api/jobs'), 5000);
    const o = ov || {};
    const crawl = o.crawl || {};
    const cities = (o.cities || []).filter((c) => c.city)
      .sort((a, b) => (a.province || '').localeCompare(b.province || '', 'zh') || (+b.n || 0) - (+a.n || 0));
    const rate = (c) => pct(+c.reviewed || 0, +c.n || 0);
    // 柱状图只放景区最多的 12 个城市（全国 300 多个城市放不下），完整的在下面的表里
    const big = [...cities].sort((a, b) => (+b.n || 0) - (+a.n || 0)).slice(0, 12);
    const top = Math.max(5, ...big.map(rate));
    const T = +o.total || 0, A = +o.approved || 0, S = +o.skipped || 0, R = Math.max(0, T - A - S);
    const cityCols = [
      { title: '省份', dataIndex: 'province', width: 96, render: (v) => html`<div className="ell muted" title=${v || ''}>${(v || '').replace(/(省|市|自治区|壮族|回族|维吾尔)+$/, '')}</div>` },
      { title: '城市', dataIndex: 'city', width: 130, render: (v) => html`<div className="ell" title=${v}>${shortCity(v)}</div>` },
      { title: '景区', dataIndex: 'n', width: 64, align: 'right', render: fmt },
      { title: '审核进度', dataIndex: 'reviewed', render: (v, r) => html`<div style=${{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <div className="bar-track" style=${{ flex: 1 }}><i style=${{ width: `${Math.min(100, rate(r))}%` }}></i></div>
          <span className="nw" style=${{ width: 92, textAlign: 'right' }}><b>${fmt(v || 0)}</b><span className="muted">/${fmt(r.n)}</span></span></div>` },
      { title: '跳过', dataIndex: 'skipped', width: 56, align: 'right', render: (v) => fmt(v || 0) },
      { title: '已采 POI', dataIndex: 'pois', width: 76, align: 'right', render: fmt },
      { title: '图片', dataIndex: 'images', width: 80, align: 'right', render: fmt },
    ];
    const box = useRef(null); const h = useHeight(box);
    const recent = (jobs || []).slice(0, 6);
    return html`<div className="ov">
      <div className="hero">
        <h2>景区 POI<br />数据工作台</h2>
        <div className="acts">
          <${Button} className="btn-dark" icon=${html`<${Ic.IconChevronRight} />`} iconPosition="right" onClick=${() => go('review')}>开始核对<//>
          <${Button} theme="borderless" style=${{ height: 40, borderRadius: 12, background: 'rgba(255,255,255,.6)' }} onClick=${() => go('gallery')}>看图片<//>
        </div>
        <div className="art" dangerouslySetInnerHTML=${{ __html: HERO_SVG }}></div>
        <div className="glass">
          <div className="kpi"><div className="k">已审核景区</div><div className="v">${fmt(A)}</div>
            <div className="s">规则 ${fmt(o.auto_approved)} · AI ${fmt(o.ai_approved)} · 人工 ${fmt(o.manual_approved)} · 共 ${fmt(T)}</div></div>
          <div className="kpi"><div className="k">已采景区</div><div className="v">${fmt(o.scenics_collected)}</div>
            <div className="s">可采 ${fmt(o.scenics_with_pois)} · POI ${fmt((crawl.done || 0) + (crawl.empty || 0))}/${fmt(o.crawlable_pois)}</div></div>
          <div className="kpi"><div className="k">点评图片</div><div className="v">${fmt(o.images)}</div>
            <div className="s">${o.ods_table || '交付表'} ${fmt(o.ods_rows)} 行</div></div>
        </div>
      </div>
      <div className="ov-right">
        <${Card} title="各城市审核完成率" sub=${cities.length > 12 ? '景区最多的 12 个城市' : '已审核 / 景区数'} className="chart-card">
          <div style=${{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0 }}>
            <div className="cols">${big.map((c) => html`<${Tooltip} key=${c.city} content=${`${shortCity(c.city)}：已审核 ${fmt(c.reviewed || 0)} / ${fmt(c.n)}（${rate(c)}%）`}>
              <div className="c"><span className="val">${rate(c)}%</span><div className="col" style=${{ height: `${(rate(c) / top) * 82}%` }}></div></div><//>`)}</div>
            <div className="cols-x">${big.map((c) => html`<span key=${c.city}>${shortCity(c.city)}</span>`)}</div>
          </div>
        <//>
        <${Card} title="审核完成度" sub=${`共 ${fmt(T)} 个景区`} className="chart-card">
          <div className="donut-wrap">
            <${Donut} parts=${[{ k: '已审核', v: A, c: '#6c4dff' }, { k: '已跳过', v: S, c: '#e0703a' }, { k: '待核对', v: R, c: '#e7e5e4' }]} />
            <div>
              <div className="big">${pct(A, T)}%</div>
              <div className="legend">
                <span><i style=${{ background: '#6c4dff' }}></i>已审核 ${fmt(A)}</span>
                <span><i style=${{ background: '#e0703a' }}></i>已跳过 ${fmt(S)}<a style=${{ marginLeft: 6, fontSize: 12 }} onClick=${() => go('review')}>去处理</a></span>
                <span><i style=${{ background: '#e7e5e4' }}></i>待核对 ${fmt(R)}</span>
              </div>
            </div>
          </div>
        <//>
      </div>
      <${Card} title="各城市进度" sub=${`${fmt(cities.length)} 个城市 · 点一行看该城市的景区`} bodyClass="flush">
        <div className="fill" ref=${box}>${h > 0 && html`<${Table} size="small" columns=${cityCols} dataSource=${cities} rowKey="city"
          pagination=${false} scroll=${{ y: h - 41 }} loading=${!ov} onRow=${(r) => ({ onClick: () => go('data', { city: r.city }), style: { cursor: 'pointer' } })} />`}</div>
      <//>
      <div className="ov-bottom-right">
        <${Card} title="正在采集" bodyClass="scroll" style=${{ maxHeight: 260 }}>
          <div style=${{ marginBottom: 10 }}><${FollowControls} follow=${follow} refresh=${refreshFollow} /></div>
          ${follow && follow.paused && follow.message && html`<${Banner} type="warning" description=${follow.message} closeIcon=${null} style=${{ marginBottom: 8 }} />`}
          <${CrawlNow} active=${follow && follow.active} refresh=${refreshFollow} />
        <//>
        <${Card} title="最近任务" extra=${html`<a onClick=${() => go('jobs')}>任务中心</a>`} bodyClass="scroll">
          ${recent.length ? recent.map((j) => html`<div className="job-item" key=${j.id} onClick=${() => go('jobs', { id: j.id })}>
            <div style=${{ display: 'flex', gap: 8, alignItems: 'center' }}><b>#${j.id} ${j.type_name}</b>${jobTag(j.status)}<span style=${{ flex: 1 }}></span>
              <${Text} type="tertiary" size="small">${(j.started || j.created || '').slice(5, 16)}<//></div>
            <${Text} type="tertiary" size="small" ellipsis=${{ showTooltip: true }} style=${{ width: '100%' }}>${(j.last || '').slice(9)}<//>
          </div>`) : html`<${Empty} description="还没有任务" />`}
        <//>
      </div>
    </div>`;
  }

  // ------------------------------------------------------------ 核对（嵌入 panel.js，常驻不卸载）
  let panelLoaded = false;
  function ReviewPage({ visible, query, follow, refreshFollow }) {
    const host = useRef(null);
    useEffect(() => {
      if (!visible || panelLoaded) return;
      panelLoaded = true;
      window.hqCall = (m, p) => post('/api/rpc/' + m, p).catch((e) => ({ error: e.message }));
      window.HQ_EMBED = host.current;
      const sc = document.createElement('script'); sc.src = '/panel.js?v=' + Date.now(); document.body.appendChild(sc);
    }, [visible]);
    useEffect(() => {
      if (visible && query.scenic_id) {
        const t = setTimeout(() => window.dispatchEvent(new CustomEvent('hq:open', { detail: { scenic_id: query.scenic_id } })), panelLoaded ? 600 : 1500);
        return () => clearTimeout(t);
      }
      return undefined;
    }, [visible, query.scenic_id]);
    const a = ((follow && follow.active) || []).find((x) => x.source === 'follow');
    return html`<div className="page" style=${{ display: visible ? 'flex' : 'none' }}>
      <div className="follow-strip">
        <${FollowControls} follow=${follow} refresh=${refreshFollow} />
        <div className="now">${a ? html`
          <${Spin} size="small" />
          <span className="txt">正在采：<b>${a.scenic_name} / ${a.poi_name}</b> · 第 ${a.pages}/${a.max_pages} 页 · 新增 ${a.images} 张</span>
          <${Button} size="small" type="primary" theme="light" icon=${html`<${Ic.IconChevronRight} />`} iconPosition="right" onClick=${() => skipPoi('follow', refreshFollow)}>下一个 POI<//>`
          : html`<${Text} type="tertiary" size="small">${followState(follow)[2]}<//>`}</div>
      </div>
      <div className="card review-card"><div id="review-host" ref=${host}></div></div>
    </div>`;
  }

  // ------------------------------------------------------------ 图片采集
  function ImagesPage({ follow, refreshFollow, cities }) {
    const [p, setP] = useState({ city: '', grade: '', q: '', max_pages: 20, max_images: 300, empty_pages: 10, limit: 0, refresh: false });
    const [flt, setFlt] = useState({ status: '', q: '' });
    const [kw, setKw] = useState('');
    const list = useInfinite('/api/crawl_records', flt, 50);
    const set = (k) => (v) => setP((o) => ({ ...o, [k]: v }));
    const submit = async () => {
      try {
        const j = await post('/api/jobs', { type: 'images', params: p });
        Toast.success(`已提交采集任务 #${j.id}`);
        refreshFollow();
      } catch (e) { Toast.error(e.message); }
    };
    // 正在采集时，每 5 秒刷新一次记录表的第一屏
    useEffect(() => {
      const t = setInterval(() => { if (!document.hidden && (follow && follow.active && follow.active.length)) list.reload(); }, 8000);
      return () => clearInterval(t);
    });
    const cols = [
      { title: 'POI', dataIndex: 'poi_name', width: 340, render: (v, r) => html`<div className="cell-2">
          <div className="t ell" title=${v}>${v || '—'}</div>
          <div className="d ell">${r.scenic_name || r.scenic_id}${r.city ? ' · ' + shortCity(r.city) : ''} · poiId ${r.poi_id}</div></div>` },
      { title: '状态', dataIndex: 'status', width: 84, render: crawlTag },
      { title: '页数', dataIndex: 'pages_done', width: 64, align: 'right', render: (v) => html`<span className="num">${fmt(v)}</span>` },
      { title: '点评', dataIndex: 'review_qty', width: 110, align: 'right', render: (v, r) => html`<span className="num nw">${fmt(v)}<span className="muted"> / ${fmt(r.total_count)}</span></span>` },
      { title: '新增图片', dataIndex: 'image_qty', width: 96, align: 'right', render: (v) => html`<span className="num">${fmt(v)}</span>` },
      { title: '说明', dataIndex: 'message', render: (v) => html`<div className="ell muted sm" title=${v || ''}>${v || '—'}</div>` },
      { title: '更新', dataIndex: 'updated_at', width: 112, render: (v) => html`<span className="num muted sm nw" title=${v || ''}>${(v || '').slice(5, 16)}</span>` },
      { title: '', dataIndex: 'op', width: 150, render: (v, r) => html`<span className="links nw">
          <a onClick=${() => go('gallery', { scenic_id: r.scenic_id, poi_id: r.poi_id })}>看图片</a>
          ${r.poi_uri && html`<a className="sec" href=${r.poi_uri} target="_blank" rel="noreferrer">携程页面</a>`}</span>` },
    ];
    const statusOpts = [{ value: '', label: '全部' }, { value: 'done', label: '完成' }, { value: 'empty', label: '无图' }, { value: 'limited', label: '疑似限流' }, { value: 'partial', label: '部分' }, { value: 'failed', label: '失败' }, { value: 'running', label: '采集中' }];
    return html`<div className="page">
      <div className="row2 even" style=${{ flex: 'none' }}>
        <${Card} title="批量采集" sub="已审核景区保留的 POI"
          help="对已审核（approval=1）景区保留的每个 POI：打开携程主页，第一页读页面里的 __NEXT_DATA__，之后点「下一页」读 getCommentCollapseList，把点评图片写进 MySQL。采过的 POI 自动跳过；没有图片的 POI 记为「无图」并立即换下一个。数字填 0 表示不限。">
          <div className="form">
            <${Field} label="采集范围">
              <${CitySelect} value=${p.city} onChange=${set('city')} cities=${cities} style=${{ width: 130 }} />
              <${Input} value=${p.grade} onChange=${set('grade')} placeholder="等级，如 5A,4A" style=${{ width: 140 }} showClear />
              <${Input} value=${p.q} onChange=${set('q')} placeholder="景区名 / 景区ID" style=${{ width: 180 }} showClear />
            <//>
            <${Field} label="每个 POI">
              <span className="lbl">最多</span><${InputNumber} hideButtons value=${p.max_pages} onChange=${set('max_pages')} min=${1} style=${{ width: 96 }} suffix="页" />
              <${InputNumber} hideButtons value=${p.max_images} onChange=${set('max_images')} min=${0} style=${{ width: 106 }} suffix="张" />
            <//>
            <${Field} label="换下一个">
              <span className="lbl">连续</span><${InputNumber} hideButtons value=${p.empty_pages} onChange=${set('empty_pages')} min=${0} style=${{ width: 96 }} suffix="页" />
              <span className="lbl">没有新图片</span>
            <//>
            <${Field} label="本次">
              <span className="lbl">最多</span><${InputNumber} hideButtons value=${p.limit} onChange=${set('limit')} min=${0} style=${{ width: 116 }} suffix="个 POI" />
              <${Checkbox} checked=${p.refresh} onChange=${(e) => set('refresh')(e.target.checked)}>已采过的也重采<//>
              <span style=${{ flex: 1 }}></span>
              <${Button} theme="solid" icon=${html`<${Ic.IconPlay} />`} onClick=${submit}>开始采集<//>
            <//>
          </div>
        <//>
        <${Card} title="正在采集" extra=${html`<${FollowControls} follow=${follow} refresh=${refreshFollow} />`} bodyClass="flush">
          <div style=${{ padding: '4px 18px 10px', flex: 'none' }}>
            ${follow && follow.paused && follow.message && html`<${Banner} type="warning" description=${follow.message} closeIcon=${null} style=${{ marginBottom: 8 }} />`}
            <${CrawlNow} active=${follow && follow.active} refresh=${refreshFollow} />
          </div>
          <div style=${{ flex: 1, minHeight: 90, padding: '0 18px 16px', display: 'flex' }}><${LogBox} lines=${follow && follow.log} style=${{ flex: 1 }} /></div>
        <//>
      </div>
      <${Card} title="POI 采集记录" sub=${list.total != null ? `${fmt(list.total)} 个` : ''} className="fill" bodyClass="flush"
        extra=${html`<span className="toolbar">
          <${Select} value=${flt.status} onChange=${(v) => setFlt((o) => ({ ...o, status: v }))} optionList=${statusOpts} style=${{ width: 110 }} />
          <${Input} value=${kw} onChange=${setKw} onEnterPress=${() => setFlt((o) => ({ ...o, q: kw.trim() }))} placeholder="POI 名 / poiId / 景区ID，回车"
            prefix=${html`<${Ic.IconSearch} />`} style=${{ width: 260 }} showClear onClear=${() => setFlt((o) => ({ ...o, q: '' }))} />
          <${Button} icon=${html`<${Ic.IconRefresh} />`} onClick=${list.reload} />
        </span>`}>
        <${InfiniteTable} list=${list} columns=${cols} rowKey=${(r) => `${r.scenic_id}_${r.poi_id}`} emptyText="还没有采集记录" unit="个 POI" />
      <//>
    </div>`;
  }

  // ------------------------------------------------------------ 数据预览
  function DataPage({ query, cities }) {
    const init = () => ({ city: query.city || '', status: query.status || 'all', grade: query.grade || '', q: query.q || '' });
    const [f, setF] = useState(init);
    const [kw, setKw] = useState(query.q || '');
    useEffect(() => { setF(init()); setKw(query.q || ''); }, [query.city, query.status, query.grade, query.q]); // eslint-disable-line
    const list = useInfinite('/api/scenic_table', f, 50);
    const [cur, setCur] = useState(null);
    const cols = [
      { title: '景区', dataIndex: 'name', render: (v, r) => html`<div className="cell-2"><div className="t">${v}</div><div className="d">${r.id}</div></div>` },
      { title: '城市 / 区县', dataIndex: 'city', width: 140, render: (v, r) => html`<span className="nw">${shortCity(v)} / ${r.district || '—'}</span>` },
      { title: '等级', dataIndex: 'grade', width: 64 },
      { title: '状态', dataIndex: 'status', width: 92, render: (v, r) => scenicTag(r) },
      { title: '保留的携程 POI', dataIndex: 'pois', render: (v) => html`<div className="tags">${(v || []).slice(0, 4).map((p) => html`<${Tag} key=${p.poiId} size="small" color="violet" type="light">${p.poiName}${p.images ? ` · ${p.images}` : ''}<//>`)}
          ${(v || []).length > 4 && html`<${Tag} size="small" color="grey">+${v.length - 4}<//>`}${!(v || []).length && html`<${Text} type="quaternary">—<//>`}</div>` },
      { title: '图片采集', dataIndex: 'collect', width: 96, render: (v, r) => collectTag(r) },
      { title: '图片', dataIndex: 'images', width: 70, align: 'right', render: fmt },
      { title: '核对', dataIndex: 'updated_at', width: 120, render: (v, r) => html`<div className="cell-2"><div className="d">${r.reviewer || (/^自动审核/.test(r.note || '') ? 'auto' : '')}</div>
          <div className="d num nw" title=${v || ''}>${(v || '').slice(5, 16)}</div></div>` },

    ];
    const setK = (k) => (v) => setF((o) => ({ ...o, [k]: v }));
    return html`<div className="page">
      <${Card} title="景区数据" sub=${list.total != null ? `共 ${fmt(list.total)} 个景区` : ''} className="fill" bodyClass="flush"
        extra=${html`<span className="toolbar">
          <${CitySelect} value=${f.city} onChange=${setK('city')} cities=${cities} />
          <${Select} value=${f.status} onChange=${setK('status')} optionList=${STATUS_OPTS} style=${{ width: 120 }} />
          <${Select} value=${f.grade} onChange=${setK('grade')} style=${{ width: 110 }}
            optionList=${[{ value: '', label: '全部等级' }].concat(['5A', '4A', '3A', '2A', '1A'].map((g) => ({ value: g, label: g })))} />
          <${Input} value=${kw} onChange=${setKw} onEnterPress=${() => setK('q')(kw.trim())} placeholder="景区名 / 别名 / 景区ID，回车" prefix=${html`<${Ic.IconSearch} />`}
            style=${{ width: 240 }} showClear onClear=${() => setK('q')('')} />
          <${Button} icon=${html`<${Ic.IconDownload} />`} onClick=${() => window.open('/api/export.csv')}>导出 CSV<//>
        </span>`}>
        <${InfiniteTable} list=${list} columns=${cols} rowKey="id" onRowClick=${setCur} emptyText="没有符合条件的景区" unit="个景区" />
      <//>
      <${ScenicSheet} x=${cur} onClose=${() => setCur(null)} />
    </div>`;
  }

  function ScenicSheet({ x, onClose }) {
    if (!x) return html`<${SideSheet} visible=${false} onCancel=${onClose} />`;
    const data = [
      { key: '景区ID', value: x.id }, { key: '省市区', value: [x.province, x.city, x.district].filter(Boolean).join(' / ') },
      { key: '地址', value: x.address || '—' }, { key: '坐标', value: x.lng ? `${x.lng}, ${x.lat}` : '—' },
      { key: '别名', value: x.alias || '—' }, { key: '核心景点', value: x.core_spots || '—' },
      { key: '审核', value: html`<span>${scenicTag(x)} ${x.reviewer ? ' ' + x.reviewer : ''} ${x.updated_at || ''}</span>` },
      { key: '备注', value: x.note || '—' },
    ];
    return html`<${SideSheet} visible=${true} onCancel=${onClose} width=${560}
      title=${html`<span>${x.name} ${x.grade && html`<${Tag} color="violet" size="small" style=${{ marginLeft: 6 }}>${x.grade}<//>`}</span>`}>
      <${Descriptions} data=${data} align="left" size="small" />
      <div className="toolbar" style=${{ margin: '16px 0' }}>
        <${Button} theme="solid" icon=${html`<${Ic.IconCheckboxTick} />`} onClick=${() => { onClose(); go('review', { scenic_id: x.id }); }}>去核对<//>
        <${Button} icon=${html`<${Ic.IconGallery} />`} onClick=${() => { onClose(); go('gallery', { scenic_id: x.id }); }}>看图片（${fmt(x.images)}）<//>
      </div>
      <h4 style=${{ margin: '8px 0' }}>保留的携程 POI（${(x.pois || []).length}）</h4>
      ${(x.pois || []).length ? x.pois.map((p) => html`<div className="poi-item" key=${p.poiId}>
        <div className="t"><b>${p.poiName}</b><${Text} type="tertiary" size="small">poiId ${p.poiId}<//><span style=${{ flex: 1 }}></span>
          ${p.crawl ? crawlTag(p.crawl) : html`<${Tag} size="small" color="grey">未采<//>`}<${Tag} size="small" color=${p.images ? 'green' : 'grey'}>图片 ${p.images || 0}<//></div>
        ${p.crawl_msg && html`<div className="d">采集：${p.crawl_msg}</div>`}
        <div className="d"><${Ic.IconMapPin} size="small" /> ${p.addr || '—'}${p.lat ? ` · ${p.lon}, ${p.lat}` : ''}</div>
        <div className="a">${p.poiUri && html`<a href=${p.poiUri} target="_blank" rel="noreferrer">携程页面 <${Ic.IconExternalOpen} size="small" /></a>`}
          <a onClick=${() => { onClose(); go('gallery', { poi_id: p.poiId }); }}>看这个 POI 的图片</a></div>
      </div>`) : html`<${Empty} description="还没有保留的 POI" />`}
    <//>`;
  }

  // ------------------------------------------------------------ 图片预览
  function Thumb({ x, onOpen, selecting, selected, onToggle }) {
    const [bad, setBad] = useState(false);
    return html`<div className=${'ph' + (selecting ? ' selecting' : '') + (selected ? ' selected' : '')}
        onClick=${(e) => (selecting ? onToggle(e) : onOpen())} title=${`${x.scenic_name} / ${x.poi_name}`}>
      <span className="pick" title=${selected ? '取消选择' : '选择（Shift 连选）'} onClick=${(e) => { e.stopPropagation(); onToggle(e); }}></span>
      ${bad ? html`<div className="broken"><div><${Ic.IconImage} size="extra-large" /><div>图片加载失败</div></div></div>`
        : html`<img loading="lazy" referrerPolicy="no-referrer" src=${x.image_thumb_url || x.image_url} onError=${() => setBad(true)} alt="" />`}
      ${x.review_score != null && html`<span className="score">★ ${x.review_score}</span>`}
      <div className="cap"><b>${x.poi_name}</b><span>${x.scenic_name} · ${(x.review_publish_time || '').slice(0, 10)}</span></div>
    </div>`;
  }

  /** 大图 + 右侧图片信息；← → 翻页，Esc 关闭，翻到已加载的末尾会自动加载下一页 */
  function Viewer({ list, index, setIndex, onClose, onDelete }) {
    const x = list.items[index];
    const [bad, setBad] = useState(false);
    useEffect(() => setBad(false), [index]);
    const prev = () => { if (index > 0) setIndex(index - 1); };
    const next = () => { if (index < list.items.length - 1) setIndex(index + 1); };
    useEffect(() => {
      const f = (e) => {
        if (e.key === 'Escape') onClose();
        else if (e.key === 'ArrowLeft') prev();
        else if (e.key === 'ArrowRight') next();
        else if (e.key === 'Delete' && onDelete && list.items[index]) onDelete([list.items[index].record_id]);
      };
      window.addEventListener('keydown', f);
      return () => window.removeEventListener('keydown', f);
    });
    useEffect(() => { if (index >= list.items.length - 6 && list.hasMore && !list.loading) list.loadMore(); }, [index, list.items.length]); // eslint-disable-line
    if (!x) return null;
    const close = (e) => { if (e.target === e.currentTarget) onClose(); };
    const row = (k, v) => html`<span>${k}</span><div>${v == null || v === '' ? '—' : v}</div>`;
    return html`<div className="viewer">
      <div className="stage" onClick=${close}>
        <div className="top">
          <span>${fmt(index + 1)} / ${fmt(list.total)}</span><span style=${{ flex: 1 }}></span>
          <span className="muted">← → 翻页 · Esc 关闭</span>
          <button className="close" title="关闭 (Esc)" onClick=${onClose}><${Ic.IconClose} /></button>
        </div>
        ${bad ? html`<div className="broken"><${Ic.IconImage} size="extra-large" /><div>图片加载失败</div><a href=${x.image_url} target="_blank" rel="noreferrer">打开原链接</a></div>`
          : html`<img key=${x.record_id} src=${x.image_url} referrerPolicy="no-referrer" onError=${() => setBad(true)} alt="" />`}
        <button className="nav l" disabled=${index === 0} onClick=${prev} title="上一张 (←)"><${Ic.IconChevronLeft} /></button>
        <button className="nav r" disabled=${index >= list.items.length - 1} onClick=${next} title="下一张 (→)"><${Ic.IconChevronRight} /></button>
      </div>
      <aside className="info">
        <h2>${x.poi_name}</h2>
        <div className="scn">${x.scenic_name} · ${x.scenic_id}</div>
        <div className="tags">
          ${x.review_score != null && html`<${Tag} color="amber">★ ${x.review_score} 分<//>`}
          <${Tag} color="grey">${shortCity(x.city)}${x.district ? ' · ' + x.district : ''}<//>
          ${x.tourist_type && html`<${Tag} color="violet">${x.tourist_type}<//>`}
          ${x.width && html`<${Tag} color="grey">${x.width} × ${x.height}<//>`}
        </div>
        <div className="quote">${x.review_content || html`<span className="muted">没有存点评内容（之前采的图片没存，重采后会有）</span>`}</div>
        <div className="sec">图片</div>
        <div className="kv">
          <span>record_id</span><div><${Text} copyable size="small">${x.record_id}<//></div>
          <span>image_id</span><div><${Text} copyable size="small">${String(x.image_id)}<//></div>
          ${row('携程 imageId', x.ctrip_image_id)}${row('采集时间', x.collect_time)}${row('数据来源', x.data_source)}
        </div>
        <div className="sec">点评</div>
        <div className="kv">${row('点评 ID', x.review_id)}${row('发布时间', x.review_publish_time)}${row('出游类型', x.tourist_type)}</div>
        <div className="sec">POI / 景区</div>
        <div className="kv">${row('poiId', x.poi_id)}${row('POI 图片总数', fmt(x.total_count))}${row('POI 点评总数', fmt(x.comment_total))}
          ${row('省市区', [x.province, x.city, x.district].filter(Boolean).join(' / '))}${row('景区坐标', x.lon != null ? `${x.lon}, ${x.lat}` : null)}</div>
        <div className="links">
          <${Button} size="small" theme="solid" icon=${html`<${Ic.IconExternalOpen} />`} onClick=${() => window.open(x.image_url, '_blank', 'noreferrer')}>打开原图<//>
          ${x.review_url && html`<${Button} size="small" onClick=${() => window.open(x.review_url, '_blank', 'noreferrer')}>点评详情<//>`}
          ${x.poi_uri && html`<${Button} size="small" onClick=${() => window.open(x.poi_uri, '_blank', 'noreferrer')}>携程 POI 页面<//>`}
          <${Button} size="small" theme="borderless" onClick=${() => { onClose(); go('gallery', { scenic_id: x.scenic_id, poi_id: x.poi_id }); }}>只看这个 POI<//>
          <${Button} size="small" theme="borderless" onClick=${() => { onClose(); go('data', { q: x.scenic_id }); }}>景区数据<//>
          ${onDelete && html`<${Button} size="small" type="danger" theme="light" icon=${html`<${Ic.IconDelete} />`} onClick=${() => onDelete([x.record_id])}>删除这张（Delete）<//>`}
        </div>
      </aside>
    </div>`;
  }

  const SCORE_OPTS = [{ value: '', label: '全部评分' }, { value: '5', label: '5 分' }, { value: '4', label: '4 分及以上' }, { value: '3', label: '3 分及以上' }];
  const SORT_OPTS = [{ value: 'collect', label: '最新采集' }, { value: 'publish', label: '最新点评' }, { value: 'score', label: '评分最高' }, { value: 'size', label: '尺寸最大' }];

  /** 图片导出 CSV：按校验要求——手册字段（不含分区字段 travel_date），只含已审核景区当前保留 POI 的图片（景区 ↔ POI 强对应），真实数据不截断 */
  function ImageExport({ city, onClose }) {
    const [scope, setScope] = useState('all');
    const [st, setSt] = useState(null);
    const [busy, setBusy] = useState(false);
    const q = scope === 'city' && city ? `city=${encodeURIComponent(city)}` : '';
    useEffect(() => {
      setBusy(true); setSt(null);
      api('/api/images/delivery/stats' + (q ? '?' + q : '')).then(setSt).catch((e) => Toast.error(e.message)).finally(() => setBusy(false));
    }, [q]);
    return html`<${Modal} title="导出图片数据（CSV）" visible onCancel=${onClose} footer=${null} width=${560}>
      <div className="form" style=${{ gridTemplateColumns: '84px minmax(0, 1fr)' }}>
        <${Field} label="范围"><${RadioGroup} type="button" value=${scope} onChange=${(e) => setScope(e.target.value)}>
          <${Radio} value="all">全部数据<//><${Radio} value="city" disabled=${!city}>${city ? `只要 ${city}` : '当前城市（未选）'}<//><//><//>
        <${Field} label="量级">${busy || !st ? html`<${Spin} size="small" />` : html`<span><b>${fmt(st.scenics)}</b> 个景区 · <b>${fmt(st.pois)}</b> 个 POI · <b>${fmt(st.images)}</b> 张图片
          ${st.dropped_unconfirmed ? html`<span className="muted sm">（${fmt(st.dropped_unconfirmed)} 张因景区未审核或 POI 已取消，不导出）</span>` : ''}</span>`}<//>
        <${Field} label="字段"><span className="muted sm">${'record_id、poi_id、poi_name、scenic_id、scenic_name、image_url、lon、lat、province、city、district、total_count、review_id、image_id、width、height、collect_time、data_source、is_modified'}（手册字段，不含分区字段 travel_date）</span><//>
        <${Field} label="规则"><span className="muted sm">只含已审核景区当前保留的 POI 的图片（景区 ↔ POI 强对应）；真实数据不截断；按景区、POI 排序；UTF-8 带 BOM，Excel 直接打开</span><//>
      </div>
      <div style=${{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 18 }}>
        <${Button} onClick=${onClose}>取消<//>
        <a className="semi-button semi-button-primary semi-button-solid" style=${{ padding: '0 16px', height: 32, display: 'inline-flex', alignItems: 'center', gap: 6, borderRadius: 6, color: '#fff', textDecoration: 'none',
            pointerEvents: st && st.images ? 'auto' : 'none', opacity: st && st.images ? 1 : 0.5 }}
          href=${'/api/images/delivery?fmt=csv' + (q ? '&' + q : '')} onClick=${() => { Toast.info('开始下载，数据多时浏览器会持续下载一会儿'); onClose(); }}><${Ic.IconDownload} />下载 CSV<//a>
      </div>
    <//>`;
  }

  function GalleryPage({ query }) {
    const init = () => ({ city: query.city || '', scenic_id: query.scenic_id || '', poi_id: query.poi_id || '', score_min: query.score_min || '',
      sort: query.sort || 'collect', q: query.q || '' });
    const [f, setF] = useState(init);
    useEffect(() => { setF(init()); }, [query.city, query.scenic_id, query.poi_id, query.q]); // eslint-disable-line
    const [scq, setScq] = useState('');
    const deb = useRef(null);
    const onScenicSearch = (v) => { clearTimeout(deb.current); deb.current = setTimeout(() => setScq(v || ''), 250); };
    const [fac] = usePoll(() => api(`/api/image_facets?${qs({ city: f.city, scenic_id: f.scenic_id, q: scq })}`), 0, [f.city, f.scenic_id, scq]);
    const facets = fac || { scenics: [], pois: [], cities: [] };
    const list = useInfinite('/api/images', f, 60);
    const box = useRef(null); const sentinel = useRef(null);
    const [vi, setVi] = useState(-1);
    const [expOpen, setExpOpen] = useState(false);
    const [selMode, setSelMode] = useState(false);
    const [sel, setSel] = useState(() => new Set());
    const lastPick = useRef(-1);
    const exitSel = () => { setSelMode(false); setSel(new Set()); lastPick.current = -1; };
    const toggle = (i, e) => {
      setSelMode(true);
      setSel((old) => {
        const n = new Set(old);
        const id = list.items[i].record_id;
        if (e && e.shiftKey && lastPick.current >= 0) {  // Shift：连选一段
          const [a, b] = [Math.min(lastPick.current, i), Math.max(lastPick.current, i)];
          for (let k = a; k <= b; k++) n.add(list.items[k].record_id);
        } else if (n.has(id)) n.delete(id); else n.add(id);
        lastPick.current = i;
        return n;
      });
    };
    const doDelete = (ids, after) => {
      if (!ids.length) return;
      Modal.confirm({
        title: `删除 ${ids.length} 张图片？`,
        content: '会同时从图片表和交付表 ods_prd_poi_image_di 删除；删掉的图片会记下来，之后再采集同一景区也不会写回。',
        okText: '删除', cancelText: '取消', okButtonProps: { type: 'danger', theme: 'solid' },
        onOk: async () => {
          try {
            const r = await post('/api/images/delete', { record_ids: ids });
            const gone = new Set(ids);
            list.remove((x) => gone.has(x.record_id));
            Toast.success(`已删除 ${r.deleted} 张（交付表 ${r.ods_deleted} 行）`);
            if (after) after();
          } catch (e) { Toast.error(e.message); }
        },
      });
    };
    useEffect(() => {  // 选择模式下：Esc 退出，Delete 删除已选
      if (!selMode || vi >= 0) return undefined;
      const f = (e) => { if (e.key === 'Escape') exitSel(); else if (e.key === 'Delete' && sel.size) doDelete([...sel], exitSel); };
      window.addEventListener('keydown', f);
      return () => window.removeEventListener('keydown', f);
    });
    useEffect(() => {
      if (!sentinel.current) return undefined;
      const io = new IntersectionObserver(([e]) => { if (e.isIntersecting) list.loadMore(); }, { root: box.current, rootMargin: '400px' });
      io.observe(sentinel.current);
      return () => io.disconnect();
    });
    useEffect(() => { if (box.current) box.current.scrollTop = 0; setVi(-1); exitSel(); }, [JSON.stringify(f)]); // eslint-disable-line
    const set = (patch) => setF((o) => ({ ...o, ...patch }));
    const cityOpts = [{ value: '', label: '全部城市' }].concat((facets.cities || []).filter((c) => c.city).map((c) => ({ value: c.city, label: `${shortCity(c.city)} · ${fmt(c.n)}` })));
    let scenicOpts = (facets.scenics || []).map((x) => ({ value: x.id, label: `${x.name} · ${fmt(x.n)}` }));
    if (f.scenic_id && !scenicOpts.some((o) => o.value === f.scenic_id)) scenicOpts = [{ value: f.scenic_id, label: f.scenic_id }].concat(scenicOpts);
    const poiOpts = (facets.pois || []).map((x) => ({ value: String(x.id), label: `${x.name} · ${fmt(x.n)}` }));
    const filtered = f.city || f.scenic_id || f.poi_id || f.score_min || f.q || f.sort !== 'collect';
    return html`<div className="page">
      <${Card} title="点评图片" sub=${list.total != null ? `共 ${fmt(list.total)} 张` : ''} className="fill" bodyClass="flush"
        extra=${html`<span className="toolbar">
          ${selMode ? html`<span className="sel-bar">
              <b>已选 ${fmt(sel.size)} 张</b>
              <${Button} size="small" theme="borderless" onClick=${() => setSel(new Set(list.items.map((x) => x.record_id)))}>全选已加载（${fmt(list.items.length)}）<//>
              <${Button} size="small" theme="borderless" type="tertiary" onClick=${exitSel}>取消（Esc）<//>
              <${Button} size="small" type="danger" theme="solid" icon=${html`<${Ic.IconDelete} />`} disabled=${!sel.size}
                onClick=${() => doDelete([...sel], exitSel)}>删除${sel.size ? `（${fmt(sel.size)}）` : ''}<//>
            </span>`
            : html`<${Button} icon=${html`<${Ic.IconCheckboxTick} />`} onClick=${() => setSelMode(true)} disabled=${!list.items.length}>选择<//>
              <${Button} theme="solid" icon=${html`<${Ic.IconDownload} />`} onClick=${() => setExpOpen(true)}>导出 CSV<//>`}
          <${Select} value=${f.city} onChange=${(v) => set({ city: v || '', scenic_id: '', poi_id: '' })} optionList=${cityOpts} style=${{ width: 140 }} />
          <${Select} value=${f.scenic_id || undefined} placeholder="全部景区（可搜索）" optionList=${scenicOpts} style=${{ width: 240 }} filter remote
            onSearch=${onScenicSearch} showClear onChange=${(v) => set({ scenic_id: v || '', poi_id: '' })} emptyContent="没有有图片的景区" />
          <${Select} value=${f.poi_id || undefined} placeholder=${f.scenic_id ? '全部 POI' : '先选景区'} disabled=${!f.scenic_id} optionList=${poiOpts}
            style=${{ width: 220 }} showClear onChange=${(v) => set({ poi_id: v || '' })} />
          <${Select} value=${f.score_min} onChange=${(v) => set({ score_min: v })} optionList=${SCORE_OPTS} style=${{ width: 120 }} />
          <${Select} value=${f.sort} onChange=${(v) => set({ sort: v })} optionList=${SORT_OPTS} style=${{ width: 140 }}
            prefix=${html`<${Ic.IconSort} style=${{ marginLeft: 8, color: 'var(--ink-3)' }} />`} />
          ${filtered && html`<${Button} theme="borderless" type="tertiary" onClick=${() => { setF({ city: '', scenic_id: '', poi_id: '', score_min: '', sort: 'collect', q: '' }); go('gallery'); }}>重置<//>`}
        </span>`}>
        <div className="gallery" ref=${box}>
          ${list.items.length ? html`<div className="grid">${list.items.map((x, i) => html`<${Thumb} key=${x.record_id} x=${x} onOpen=${() => setVi(i)}
              selecting=${selMode} selected=${sel.has(x.record_id)} onToggle=${(e) => toggle(i, e)} />`)}</div>`
            : !list.loading && html`<${Empty} description=${list.error || '没有符合条件的图片'} style=${{ padding: 60 }} />`}
          <div ref=${sentinel} className="more">${listFoot(list, '张')}</div>
        </div>
      <//>
      ${expOpen && html`<${ImageExport} city=${f.city} onClose=${() => setExpOpen(false)} />`}
      ${vi >= 0 && html`<${Viewer} list=${list} index=${vi} setIndex=${setVi} onClose=${() => setVi(-1)}
        onDelete=${(ids) => doDelete(ids, () => { if (vi >= list.items.length - 1) setVi(Math.max(-1, list.items.length - 2)); })} />`}
    </div>`;
  }

  // ------------------------------------------------------------ 客服数据（大模型改写原始客服问答 → 在线客服会话）
  const CS_INTENTS = ['门票', '门票价格', '预约', '预约购票', '开放时间', '交通', '游玩建议', '退改', '退改规则', '住宿', '餐饮', '其他'];
  const CS_TOPICS = [['ticket', '门票价格'], ['booking', '预约购票'], ['hours', '开放时间'], ['traffic', '交通停车'], ['plan', '游玩建议'],
    ['contact', '咨询投诉电话'], ['guide', '讲解服务'], ['intro', '景区介绍'], ['policy', '票务政策（退改 / 实名 / 包含范围 / 优惠证件 / 入园规则）'],
    ['transact', '订单办理（退票 / 改期 / 查订单 / 开发票，带订单号）'],
    ['inpark_transport', '园内交通（摆渡车 / 观光车 / 索道 / 游船）*'], ['facility_item', '设施项目（介绍 / 收费 / 身高年龄限制）*'],
    ['facility_status', '设施状态（是否开放 / 排队 / 维修）*'], ['inpark_guide', '园内导览（位置 / 路线 / 出入口）*'],
    ['service', '服务设施（厕所 / 寄存 / 母婴室 / 餐厅）*'], ['complaint', '投诉建议'], ['no_intent', '无业务意图（纯情绪 / 催单 / 辱骂 / 闲聊）'],
    ['mixed', '多意图复合（随机 2～3 个主题）'], ['mixed_over', '多意图超限（一句问 4 件事，保留前 3 个）'],
    ['culture', '景点讲解 / 历史文化（讲解包、RedAttractionQA）']].map(([value, label]) => ({ value, label }));
  // 意图分类（一级 / 二级，多意图逐个列出诉求）；老数据由后端按主题 / 情境 / 原始意图补上
  const csIntent = (c) => !c || !c.level1 ? '—' : html`<b>${c.level1}</b> / ${c.level2}${c.level1 === '多意图复合'
    ? html`<div className="muted">${(c.items || []).map((x, i) => `意图 ${i + 1}：${x.level1} / ${x.level2}`).join('；')}</div>` : ''}`;
  const GD_KB = [['guide', '景区讲解包'], ['redqa', 'RedAttractionQA'], ['scenic', '景区表基础资料']].map(([value, label]) => ({ value, label }));
  const GD_MODE = { guide_eval: '讲解内容评价', guide_narr: '个性化讲解' };
  const CS_GRADES = ['5A', '4A', '3A', '2A', '1A'].map((x) => ({ value: x, label: x }));
  const ymd = (d) => (d ? `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}` : '');
  const dur = (min) => (min < 90 ? `${Math.max(1, Math.round(min))} 分钟` : min < 60 * 36 ? `${(min / 60).toFixed(1)} 小时` : `${(min / 1440).toFixed(1)} 天`);
  const CS_KIND = { ok: ['green', '成功'], skipped: ['grey', '跳过·非本景区'], rejected: ['orange', '不合格'], failed: ['red', '调用失败'], cancelled: ['grey', '未处理'] };

  function Bubble({ t }) {
    const user = t.role === 'user' || t.role === '游客';
    return html`<div className=${'bubble ' + (user ? 'u' : 'a')}>
      <div className="meta">${user ? '游客' : (t.agent_id === 'ROBOT' ? '机器人' : t.agent_id ? `客服 ${t.agent_id}` : (t.role || '客服'))}${t.ts ? ' · ' + t.ts : ''}${t.msg_type === 'card' ? ' · 卡片' : ''}</div>
      <div className=${'txt' + (t.msg_type === 'card' ? ' card' : '')}>${t.text}</div></div>`;
  }

  /** 一条生成结果（客服会话 / 讲解评价 / 个性化讲解）：「处理记录」的数据交换和「数据查看」共用 */
  function RecordView({ rec }) {
    const src = rec.source || {};
    const flags = src.check_flags || [];
    const review = src.needs_review && html`<${Banner} type="warning" closeIcon=${null} style=${{ marginBottom: 8 }} description=${'需复核：' + (flags.join('；') || '质检未通过')} />`;
    const json = (what) => html`<details style=${{ marginTop: 8 }}><summary className="muted">完整 JSON（${what}）</summary><pre className="log" style=${{ maxHeight: 320 }}>${JSON.stringify(rec, null, 2)}</pre></details>`;
    const list = (x, sep = '、') => (x || []).join(sep) || '—';
    if (rec.eval_result) {
      const er = rec.eval_result, sc = er.scores, clip = rec.guide_clip || { asr_text: rec.guide_clip_txt }, dis = er.disfluency || {};
      return html`<div>${review}
        <div className="muted sm" style=${{ margin: '0 0 4px 2px' }}>guide_clip${clip.source ? ` · ${clip.source}` : ''}${clip.duration_sec != null ? ` · ${clip.duration_sec} 秒` : ''}${clip.asr_confidence != null ? ` · 置信度 ${clip.asr_confidence}` : ''}${clip.collect_time ? ` · 采集 ${clip.collect_time}` : ''}（合成文字）</div>
        <div className="gd-txt">${clip.asr_text || '—'}</div>
        <div className="muted sm" style=${{ margin: '10px 0 4px 2px' }}>以下为标准答案（eval_result），交付时在溯源 sidecar 里，不给标注员</div>
        <div className="kv sm"><span>结论</span><div><${Tag} size="small" color=${{ 合格: 'green', 需改进: 'amber', 不合格: 'red', 拒答: 'grey' }[er.verdict] || 'grey'}>${er.verdict || '—'}<//>
          ${sc ? html` 总分 <b>${sc.总分}</b> · 准确 ${sc.准确性} · 合规 ${sc.合规性} · 逻辑 ${sc.逻辑性} · 完整 ${sc.完整性} · 表达 ${sc.表达}` : html` ${(er.refusal || {}).reason || ''}`}</div>
          <span>类别</span><div>${src.category || '—'}</div>
          ${(er.issues || []).map((e, i) => html`<span key=${'e' + i} style=${{ color: '#c62828' }}>${e.category} · ${e.type}</span>
            <div key=${'f' + i}>「${e.guide_said}」${e.guide_said_2 ? `／「${e.guide_said_2}」` : ''}${e.kb_value ? ` → ${e.kb_value}` : ''}（${e.severity}）</div>`)}
          <span>讲对</span><div>${list(er.covered_facts)}</div><span>漏讲</span><div>${list(er.missed_facts)}</div>
          <span>语气词</span><div>${dis.filler_count != null ? `${dis.filler_count} 处 · 每 100 字 ${dis.per_100_chars}` : '—'}</div>
          <span>建议</span><div>${list(er.suggestions, '；')}</div></div>
        ${json('样例结构 + 标准答案 + source')}</div>`;
    }
    if (rec.reference_narration) {
      const rn = rec.reference_narration, tp = rec.task_params || {}, kb = rec.sub_poi_knowledge || {};
      return html`<div>${review}
        <div className="muted sm" style=${{ margin: '0 0 4px 2px' }}>reference_narration · ${rn.char_count} 字 / 上限 ${tp.字数上限 || '—'}${rn.style ? ' · ' + rn.style : ''}</div>
        <div className="gd-txt">${rn.text}</div>
        <div className="kv sm" style=${{ marginTop: 10 }}><span>位置</span><div>${tp.当前所处位置 || '—'}</div><span>用到的知识</span><div>${list(rn.used_facts)}</div>
          <span>个性化</span><div>${list(rn.personalization, '；')}</div><span>禁忌</span><div>${list(kb.taboos, '；')}</div>
          <span>参观须知</span><div>${list(kb.visit_rules, '；')}</div></div>
        ${json('样例结构 + 标准答案 + source')}</div>`;
    }
    return html`<div>${review}
      <div className="kv sm"><span>我们的景区</span><div>${rec.scenic_name} <span className="muted">${rec.scenic_id || '未对到'}</span></div>
        <span>渠道 / 访客</span><div>${rec.channel} · ${rec.visitor_id}</div><span>开始 / 时长</span><div>${rec.start_time} · ${rec.session_duration_sec} 秒</div>
        <span>订单 / 结束</span><div>${rec.related_order_id || '—'} · ${rec.end_type} · 满意度 ${rec.satisfaction_score ?? '未评'}</div></div>
      <div className="chat">${(rec.turns || []).map((t) => html`<${Bubble} key=${t.turn} t=${t} />`)}</div>
      ${json('目标格式 + source')}</div>`;
  }

  function CsItemSheet({ jobId, n, onClose }) {
    const [d, setD] = useState(null);
    useEffect(() => { setD(null); if (n) api(`/api/cs/item/${jobId}/${n}`).then(setD).catch((e) => setD({ error: e.message })); }, [jobId, n]);
    const rec = d && d.record, src = d && d.source, ex = (d && d.exchange) || {};
    const expand = src && (src.mode === 'expand' || (src.mode || '').startsWith('guide_'));
    return html`<${SideSheet} visible=${!!n} onCancel=${onClose} closeOnEsc width=${1100}
      title=${d && src ? (expand ? `数据交换 · ${src.scenic_name} · ${src.topic_name} 第 ${d.variant} 版` : `数据交换 · ${src.dialogue_id} 第 ${d.variant} 版`) : '数据交换'}>
      ${!d ? html`<${Spin} />` : d.error && !src ? html`<${Banner} type="danger" description=${d.error} />` : html`
      <div className="xchg">
        ${expand ? html`<div className="col">
          <h4>① ${src.knowledge ? '讲解资料' : '景区资料'} <span className="muted">${src.scenic_id} · ${src.city || ''} · ${src.knowledge ? src.knowledge.spot : '景区表'}</span></h4>
          <div className="kv sm">${Object.entries(src.facts || {}).map(([k, v]) => html`<span key=${'k' + k}>${k}</span><div key=${'v' + k}>${v}</div>`)}</div>
          ${src.knowledge && html`<div className="muted sm" style=${{ margin: '8px 0 0' }}>出处：${src.knowledge.sources.map((x, i) => html`<span key=${i}>${i ? '；' : ''}${x.url
            ? html`<a href=${x.url} target="_blank" rel="noreferrer">${x.publisher || x.title || x.url}</a>` : (x.publisher || '') + ' ' + (x.title || '')}${x.type ? `（${x.type}）` : ''}</span>`)}</div>`}
          ${src.red_q && src.red_q.length ? html`<div className="muted sm" style=${{ marginTop: 6 }}>问法参考（RedAttractionQA）：${src.red_q.join(' / ')}</div>` : ''}
          ${src.profile && html`<h4 style=${{ marginTop: 12 }}>游客画像 <span className="muted">合成</span></h4>
            <div className="kv sm">${Object.entries(src.profile).filter(([k]) => k !== 'visitor_id').map(([k, v]) => html`<span key=${'p' + k}>${k}</span>
              <div key=${'q' + k}>${Array.isArray(v) ? v.join('、') : v == null ? '—' : String(v)}</div>`)}</div>`}
          ${(src.refs || []).length ? html`<h4 style=${{ marginTop: 12 }}>参考的真实对话 <span className="muted">只学问法，不用里面的事实</span></h4>` : ''}
          ${(src.refs || []).map((r) => html`<div key=${r.dialogue_id} style=${{ marginBottom: 10 }}>
            <div className="muted sm" style=${{ margin: '0 0 4px 2px' }}>${r.dialogue_id} · ${r.attraction_name} · ${r.intent}</div>
            <div className="chat">${(r.turns || []).map((t, i) => html`<${Bubble} key=${i} t=${t} />`)}</div></div>`)}
        </div>` : html`<div className="col">
          <h4>① 原始对话 <span className="muted">${src.dialogue_id} · ${src.data_type} · ${src.split}</span></h4>
          <div className="kv sm"><span>原始景点</span><div>${src.attraction_name}（${src.attraction_id}）</div><span>城市</span><div>${src.city}</div>
            <span>意图 / 场景</span><div>${src.intent} / ${src.scene}</div><span>来源</span><div>${src.url ? html`<a href=${src.url} target="_blank" rel="noreferrer">打开原文</a>` : '—'}</div></div>
          <div className="chat">${(src.turns && src.turns.length ? src.turns : (src.full || '').split('\n').filter(Boolean).map((x) => ({ role: x.startsWith('游客') ? '游客' : '客服', text: x.replace(/^(游客|客服)：/, '') })))
            .map((t, i) => html`<${Bubble} key=${i} t=${t} />`)}</div>
        </div>`}
        <div className="col">
          <h4>② 发给模型 <span className="muted">${ex.channel || ''} · 人设：${ex.persona || ''}${ex.situation ? ' · 情境：' + ex.situation : ''}</span></h4>
          <pre className="log" style=${{ maxHeight: 300 }}>${ex.prompt || '—'}</pre>
          <h4>③ 模型返回 <span className="muted">${ex.elapsed != null ? `用时 ${ex.elapsed} 秒` : ''}${ex.request_id ? ` · request_id ${ex.request_id}` : ''}</span></h4>
          <pre className="log" style=${{ maxHeight: 260 }}>${ex.response || d.error || '—'}</pre>
        </div>
        <div className="col">
          <h4>④ 生成结果 ${rec ? html`<span className="muted">${rec.session_id || rec.eval_task_id || rec.request_id}${d.mysql ? ' · 已写 MySQL' : ''}</span>` : ''}</h4>
          ${rec ? html`<${RecordView} rec=${rec} />`
            : d.kind === 'skipped' ? html`<${Banner} type="info" closeIcon=${null}
                description=${html`<div><b>跳过：不是在问这个景区</b></div><div style=${{ marginTop: 4 }}>${d.error}</div><div className="muted sm" style=${{ marginTop: 6 }}>我们只按真实问答改写；换成本景区的问题就得编答案，所以不生成。这条不算不合格，再次开始时也不会重复调用模型。</div>`} />`
            : html`<${Banner} type="danger" closeIcon=${null} description=${d.error || '没有生成结果'} />`}
        </div>
      </div>`}
    <//>`;
  }

  /** 可生成总量：每个数据集一张卡片（可生成 / 已生成 / 预计用时），版数一行设置，计算明细默认收起 */
  function CsCapacity({ visible, onClose, dataDir, onStart, runs }) {
    const [v, setV] = useState({ rewrite_variants: 10, expand_variants: 7, eval_variants: 5, narr_variants: 5, workers: 32 });
    const [d, setD] = useState(null);
    const [busy, setBusy] = useState(false);
    const [more, setMore] = useState(false);
    const calc = async (vv = v) => {
      setBusy(true);
      try { setD(await post('/api/cs/capacity', { data_dir: dataDir, ...vv })); } catch (e) { Toast.error(e.message); }
      setBusy(false);
    };
    useEffect(() => { if (visible && !d) calc(); }, [visible]);
    const set = (k) => (x) => setV((o) => ({ ...o, [k]: x }));
    const eta = (n) => dur(n / (Math.max(1, v.workers) * 5));
    const num = (k, label, max) => html`<span className="cap-in"><em>${label}</em><${InputNumber} hideButtons size="small" value=${v[k]} onChange=${set(k)} min=${1} max=${max} style=${{ width: 78 }} suffix="版" /></span>`;
    const card = (title, total, lines, gen, apply) => html`<div className="cap-card">
      <div className="t">${title}</div>
      <div className="n">${fmt(total)}<small> 条</small></div>
      ${lines.map((x, i) => html`<div key=${i} className="l">${x}</div>`)}
      <div className="l">约 ${eta(total)}（${v.workers} 并发）</div>
      <div className="l">已生成 ${gen == null ? '—' : fmt(gen)}</div>
      ${apply && html`<div className="a">${apply}</div>`}
    </div>`;
    const MODE_N = { rewrite: '客服改写', expand: '客服扩展', guide_eval: '讲解内容评价', guide_narr: '个性化讲解' };
    // 直接开始：本次最多 0（全部）、版数和并发取上面这一行；先确认一次
    const startOne = (mode, n, total) => Modal.confirm({
      title: `开始生成「${MODE_N[mode]}」？`, okText: '开始生成', cancelText: '取消',
      content: `每单元 ${n} 版、全部（${fmt(total)} 条），${v.workers} 并发，约 ${eta(total)}。已生成过的会跳过，随时可以在页面上停止。`,
      onOk: () => onStart([{ mode, variants: n }], v.workers) });
    const go = (mode, n, total, label) => (runs && runs[mode]
      ? html`<${Tag} color="green" size="small">${label ? label + ' ' : ''}运行中<//>`
      : html`<${Button} size="small" theme="solid" icon=${html`<${Ic.IconPlay} />`} onClick=${() => startOne(mode, n, total)}>${label ? label + '：' : ''}开始生成<//>`);
    const startAll = () => {
      const list = [['rewrite', d.rewrite], ['expand', d.expand], ['guide_eval', d.guide_eval], ['guide_narr', d.guide_narr]].filter(([m, x]) => x && x.total && !(runs && runs[m]));
      if (!list.length) { Toast.info('都在跑了'); return; }
      Modal.confirm({ title: `同时开始 ${list.length} 个任务？`, okText: '全部开始', cancelText: '取消',
        content: `${list.map(([m, x]) => `${MODE_N[m]} ${fmt(x.total)} 条`).join('、')}。每个任务 ${v.workers} 并发，同时跑总并发约 ${list.length * v.workers}，请确认方舟账号的限额够用（不够就把并发调小）。`,
        onOk: () => onStart(list.map(([m, x]) => ({ mode: m, variants: x.variants })), v.workers) });
    };
    const gen = (...xs) => (xs.every((x) => x == null) ? null : xs.reduce((a, x) => a + (x || 0), 0));
    return html`<${Modal} title="可生成总量" visible=${visible} onCancel=${onClose} footer=${null} width=${920}>
      <div className="cap-bar">
        ${num('rewrite_variants', '客服改写', 10)}${num('expand_variants', '客服扩展', 20)}${num('eval_variants', '讲解评价', 50)}${num('narr_variants', '个性化讲解', 50)}
        <span className="cap-in"><em>并发</em><${InputNumber} hideButtons size="small" value=${v.workers} onChange=${set('workers')} min=${1} max=${128} style=${{ width: 64 }} /></span>
        <${Button} size="small" theme="solid" onClick=${() => calc()} loading=${busy} icon=${html`<${Ic.IconRefresh} />`}>计算<//>
      </div>
      ${!d ? html`<div style=${{ padding: 40, textAlign: 'center' }}><${Spin} /></div>` : html`<div>
        <div className="cap-cards">
          ${card('智能客服对话', d.rewrite.total + d.expand.total,
            [`改写 ${fmt(d.rewrite.total)}（${fmt(d.rewrite.units)} 通 × ${d.rewrite.variants} 版）`, `扩展 ${fmt(d.expand.total)}（${fmt(d.expand.units)} 单元 × ${d.expand.variants} 版）`],
            gen(d.rewrite.generated, d.expand.generated),
            onStart && html`<span className="cap-go">${go('rewrite', d.rewrite.variants, d.rewrite.total, '改写')}${go('expand', d.expand.variants, d.expand.total, '扩展')}</span>`)}
          ${d.guide_eval && card('讲解内容评价', d.guide_eval.total, [`${fmt(d.guide_eval.units)} 条知识 × ${d.guide_eval.variants} 版`],
            d.guide_eval.generated, onStart && go('guide_eval', d.guide_eval.variants, d.guide_eval.total))}
          ${d.guide_narr && card('个性化讲解', d.guide_narr.total, [`${fmt(d.guide_narr.units)} 条知识 × ${d.guide_narr.variants} 版`],
            d.guide_narr.generated, onStart && go('guide_narr', d.guide_narr.variants, d.guide_narr.total))}
          ${card('合计', d.total + (d.guide_total || 0), ['三个数据集加起来'], gen(d.rewrite.generated, d.expand.generated,
            d.guide_eval && d.guide_eval.generated, d.guide_narr && d.guide_narr.generated),
            onStart && html`<${Button} size="small" type="primary" theme="solid" icon=${html`<${Ic.IconPlay} />`} onClick=${startAll}>全部开始<//>`)}
        </div>
        <div className="muted sm" style=${{ marginTop: 10 }}>「开始生成」= 按上面的版数和并发、本次最多 0（全部）直接开跑，已生成过的跳过。可生成 = 调模型的条数，实际入库要扣掉不合格的。改版数后先点「计算」。<a style=${{ marginLeft: 8 }} onClick=${() => setMore(!more)}>${more ? '收起明细' : '看计算明细'}</a></div>
        ${more && html`<div className="cap-more">
          <div>客服改写：能对到已审核景区的真实客服对话 ${fmt(d.rewrite.units)} 通 × ${d.rewrite.variants} 版（随审核增加）</div>
          <div>客服扩展：${fmt(d.expand.scenics)} 个景区 × 有资料的主题 + 讲解资料 = ${fmt(d.expand.units)} 单元 × ${d.expand.variants} 版</div>
          <div className="cs-sc" style=${{ margin: '4px 0 8px' }}>${d.expand.by_topic.map((x) => html`<span key=${x.topic} className="chip2">${x.name}<b>${fmt(x.scenics)}</b></span>`)}</div>
          ${d.guide_eval && html`<div>讲解两类：知识 ${fmt(d.guide_eval.units)} 条（${d.guide_eval.by_kb.map((x) => `${x.name} ${fmt(x.units)}`).join('、')}）× 各自版数</div>`}
        </div>`}
      </div>`}
    <//>`;
  }

  // 带多模态思维链的导出（生成时附带的感知 + 五步推理，存在思维链表里；没有思维链的记录不导出，微调样本不含需复核的）
  const COT_FMT = { std_jsonl: '标准 JSON（感知 + 五步推理 + 结果）', sft_jsonl: '微调样本（<think> 思维链 + <answer> 结果）',
    swift_jsonl: '微调样本（ms-swift / LLaMA-Factory）' };

  /** 从 MySQL 两张表按条件导出（流式下载，百万条也行） */
  function CsExportDb({ cities, bt }) {
    const [f, setF] = useState({ ds: 'cs', method: '', city: '', scenic: '', review: '', verdict: '', range: null, fmt: 'l1_jsonl', limit: 0 });
    const gd = f.ds !== 'cs';
    const [cnt, setCnt] = useState(null);
    const [busy, setBusy] = useState(false);
    const set = (k) => (v) => { setF((o) => ({ ...o, [k]: v })); setCnt(null); };
    const qs = (extra = {}) => {
      const q = gd ? { task: f.ds, city: f.city, scenic: f.scenic, review: f.review, verdict: f.ds === 'eval' ? f.verdict : '', ...extra }
        : { method: f.method, city: f.city, scenic: f.scenic, review: f.review, date_from: f.range ? ymd(f.range[0]) : '', date_to: f.range ? ymd(f.range[1]) : '', ...extra };
      return Object.entries(q).filter(([, v]) => v !== '' && v != null && v !== 0).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&');
    };
    const count = async () => { setBusy(true); try { setCnt(await api((gd ? '/api/gd/export/count?' : '/api/cs/export/count?') + qs())); } catch (e) { Toast.error(e.message); } setBusy(false); };
    const formats = gd ? { l1_jsonl: '标注交付 L1 JSONL（不含标准答案，给标注员）', prov_jsonl: '溯源 sidecar JSONL（标准答案 + source，仅数据侧 / QC）',
      jsonl: '完整 JSONL（L1 + 答案 + source，内部用）', json: '完整 JSON 数组（内部用）', csv: '表 CSV（含 record_json）', ...COT_FMT }
      : (bt && bt.formats) || { jsonl: '会话 JSONL', json: '会话 JSON 数组', csv_sessions: '会话表 CSV', csv_turns: '轮次表 CSV' };
    const setDs = (v) => { setF((o) => ({ ...o, ds: v, fmt: 'l1_jsonl' })); setCnt(null); };
    return html`<div className="form cs-exp">
      <${Field} label="数据"><${Select} value=${f.ds} onChange=${setDs} style=${{ width: '100%' }}
        optionList=${[{ value: 'cs', label: '智能客服对话' }, { value: 'eval', label: '讲解内容评价' }, { value: 'narr', label: '个性化讲解' }]} /><//>
      ${gd ? (f.ds === 'eval' ? html`<${Field} label="结论"><${Select} value=${f.verdict} onChange=${set('verdict')} style=${{ width: '100%' }}
        optionList=${[{ value: '', label: '全部' }, { value: '合格', label: '合格' }, { value: '需改进', label: '需改进' }, { value: '不合格', label: '不合格' }]} /><//>` : '')
      : html`<${Field} label="生成方式"><${Select} value=${f.method} onChange=${set('method')} style=${{ width: '100%' }}
        optionList=${[{ value: '', label: '全部' }, { value: 'llm_rewrite', label: '改写真实对话' }, { value: 'llm_expand', label: '按景区数据扩展' }]} /><//>`}
      <${Field} label="景区"><${CitySelect} value=${f.city} onChange=${set('city')} cities=${cities} style=${{ width: 120 }} />
        <${Input} value=${f.scenic} onChange=${set('scenic')} placeholder="景区ID 或名称，逗号分隔" style=${{ flex: 1, minWidth: 100 }} showClear /><//>
      <${Field} label="质检"><${Select} value=${f.review} onChange=${set('review')} style=${{ width: '100%' }}
        optionList=${[{ value: '', label: '全部' }, { value: 'ok', label: '只要合格' }, { value: 'review', label: '只要需复核' }]} /><//>
      ${!gd && html`<${Field} label="会话日期"><${DatePicker} type="dateRange" value=${f.range} onChange=${set('range')} style=${{ width: '100%' }} density="compact" /><//>`}
      <${Field} label="格式"><${Select} value=${f.fmt} onChange=${set('fmt')} style=${{ flex: 1 }} optionList=${Object.entries(formats).map(([value, label]) => ({ value, label }))} />
        <${InputNumber} hideButtons value=${f.limit} onChange=${set('limit')} min=${0} style=${{ width: 110 }} prefix="最多" suffix="条" /><//>
      <div style=${{ gridColumn: '1 / -1', display: 'flex', alignItems: 'center', gap: 10, marginTop: 4 }}>
        <${Button} onClick=${count} loading=${busy} icon=${html`<${Ic.IconSearch} />`}>查数量<//>
        <a className="semi-button semi-button-primary semi-button-solid" style=${{ padding: '0 14px', height: 32, display: 'inline-flex', alignItems: 'center', gap: 6, borderRadius: 6, color: '#fff', textDecoration: 'none' }}
          href=${(gd ? '/api/gd/export?' : '/api/cs/export?') + qs({ fmt: f.fmt, limit: f.limit || '' })}><${Ic.IconDownload} />导出<//a>
        <span className="muted sm">${cnt ? (gd ? html`<b>${fmt(cnt.rows)}</b> 条` : html`<b>${fmt(cnt.sessions)}</b> 个会话 · ${fmt(cnt.turns)} 轮`) : ''}</span>
      </div>
      <div className="muted sm" style=${{ gridColumn: '1 / -1' }}>交付给标注员用「标注交付 L1」，同一批再导一份「溯源 sidecar」留给数据侧 / QC，两边用同一个 ID 关联。来源：${gd ? (f.ds === 'eval' ? 'dwd_guide_eval_sample_di' : 'dwd_guide_narration_sample_di') : bt ? `${bt.session_table} / ${bt.turn_table}` : 'MySQL'}。边查边下载，数据量大时浏览器会持续下载一会儿。</div>
    </div>`;
  }

  /** 「数量」三个参数是干什么的、什么时候放大（随生成方式变） */
  const VARIANT_WHAT = {
    rewrite: '同一通真实问答改写成几版不同的会话（换人设、渠道、条数、结束方式）',
    expand: '同一个景区的同一个主题生成几版（换人设、情境、渠道、参考问法、会话设定）',
    guide_eval: '同一条知识生成几版讲解（换讲解来源、问题类别、放进的问题、置信度）',
    guide_narr: '同一条知识生成几版讲解词（换合成游客画像、字数上限、风格、位置）',
  };
  function ParamHelp({ mode }) {
    return html`<div style=${{ width: 520, padding: '10px 14px', fontSize: 12.5, lineHeight: 1.75 }}>
      <div><b>版数</b>：${VARIANT_WHAT[mode] || VARIANT_WHAT.expand}。总量 = 单元数 × 版数。版数越大总量越大，但同一份资料的样本越相像（讲的事实是同一组）。</div>
      <div style=${{ marginTop: 6 }}><b>本次最多</b>：这一次最多生成几条，<b>0 = 全部</b>。只限这一次，不影响总量；用来试跑（如 200）或分批跑。停止后再点「开始生成」接着跑，生成过的不会重复。</div>
      <div style=${{ marginTop: 6 }}><b>并发</b>：同时向模型发几个请求，<b>只影响速度，不影响数量和质量</b>。每个并发约 5 条 / 分（32 并发约 150 条 / 分）。上限看方舟账号的限额：「调用失败」里出现限流（429 / 请求过多）就调小。</div>
      <div style=${{ marginTop: 10 }}><b>什么时候放大</b></div>
      <div>① 先用小版数（3～5）、本次最多 200 试跑，点几条看数据交换，再看「需复核」「不合格」的比例。</div>
      <div>② 需复核低于约 10%、不合格低于约 5%，就把本次最多改成 <b>0</b> 跑全量；并发按账号限额调到最大。</div>
      <div>③ 全量跑完还要更多数据，再<b>加版数</b>：版数是增量的，比如从 5 改到 10，只会补第 6～10 版，前 5 版不重跑。</div>
      <div>④ 需复核偏高时先别放大：点开看原因（超字数、数字资料里没有、复读……），调资料或参数后再跑。</div>
    </div>`;
  }

  /** 一键清理训练数据：选数据集 + 范围（全部 / 只清需复核），先数再删；删掉的同时清进度，下次会重新生成 */
  const CLEAN_SETS = [['cs_rewrite', '客服对话（改写）'], ['cs_expand', '客服对话（扩展）'], ['eval', '讲解内容评价'], ['narr', '个性化讲解']];
  function DataClean({ onClose, initial, onDone }) {
    const [sel, setSel] = useState(initial ? [initial] : []);
    const [scope, setScope] = useState('all');
    const [cnt, setCnt] = useState(null);
    const [busy, setBusy] = useState(false);
    useEffect(() => {
      setCnt(null);
      if (!sel.length) return;
      api(`/api/data/clear/count?datasets=${sel.join(',')}&scope=${scope}`).then((r) => setCnt(r.counts)).catch((e) => Toast.error(e.message));
    }, [sel.join(','), scope]);
    const total = cnt ? Object.values(cnt).reduce((a, x) => a + (typeof x === 'number' ? x : 0), 0) : 0;
    const go = () => Modal.confirm({
      title: total ? `确定删除 ${fmt(total)} 条？` : '确定清空这些数据集的处理记录？', content: scope === 'all' ? '会删除 MySQL 里这些数据集生成的全部样本、页面上的处理记录和日志，并清空生成进度（下次从头生成）。删除后不能恢复。'
        : '会删除这些数据集里「需复核」的样本，并从进度里去掉，下次开始生成时会重新生成它们。删除后不能恢复。',
      okText: '删除', cancelText: '取消', okButtonProps: { type: 'danger', theme: 'solid' },
      onOk: async () => {
        setBusy(true);
        try {
          const r = await post('/api/data/clear', { datasets: sel, scope });
          Toast.success('已清理：' + Object.entries(r.deleted).map(([k, v]) => `${(CLEAN_SETS.find((x) => x[0] === k) || [k, k])[1]} ${fmt(v)} 条`).join('，')
            + (r.jobs_removed ? `；处理记录 / 日志 ${r.jobs_removed} 个任务` : ''));
          onDone && onDone(); onClose();
        }
        catch (e) { Toast.error(e.message); }
        setBusy(false);
      } });
    return html`<${Modal} title="清理数据" visible onCancel=${onClose} footer=${null} width=${560}>
      <div className="form" style=${{ gridTemplateColumns: '72px minmax(0, 1fr)' }}>
        <${Field} label="数据集"><div style=${{ display: 'flex', flexWrap: 'wrap', gap: '6px 16px' }}>${CLEAN_SETS.map(([k, n]) => html`<${Checkbox} key=${k} checked=${sel.includes(k)}
          onChange=${(e) => setSel((o) => (e.target.checked ? [...o, k] : o.filter((x) => x !== k)))}>${n}${cnt && cnt[k] != null ? html`<b style=${{ marginLeft: 6 }}>${typeof cnt[k] === 'number' ? fmt(cnt[k]) + ' 条' : '?'}</b>` : ''}<//>`)}</div><//>
        <${Field} label="范围"><${RadioGroup} type="button" value=${scope} onChange=${(e) => setScope(e.target.value)}>
          <${Radio} value="all">全部<//><${Radio} value="review">只清「需复核」的（会重新生成）<//><//><//>
      </div>
      <div className="muted sm" style=${{ margin: '12px 0 0', lineHeight: 1.7 }}>删除：MySQL 里本工具生成的样本 + 页面上这些数据集的处理记录、日志和任务历史 + 生成进度。不碰景区表、图片和其他数据。有任务在跑的数据集要先停止。</div>
      <div style=${{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 16 }}>
        <${Button} onClick=${onClose}>取消<//>
        <${Button} type="danger" theme="solid" icon=${html`<${Ic.IconDelete} />`} disabled=${!sel.length || !cnt} loading=${busy} onClick=${go}>${total ? `删除 ${fmt(total)} 条` : '清空记录'}<//>
      </div>
    <//>`;
  }

  const CS_MODE_NAME = { rewrite: '改写客服对话', expand: '扩展客服对话', guide_eval: '讲解内容评价', guide_narr: '个性化讲解' };
  const CS_DEF = { data_type: '真实', split: 'train', city: '', intent: [], scenic: '', scenic_city: '', limit: 20, variants: 1, workers: 3, allow_unmapped: false,
    topics: [], grade: [], only_approved: false, kb: [], ai_model: '', ai_web_search: false, cot: true };
  const CS_DS = { rewrite: 'cs_rewrite', expand: 'cs_expand', guide_eval: 'eval', guide_narr: 'narr' };
  const CS_TD = { rewrite: { ds: 'cs', method: 'llm_rewrite' }, expand: { ds: 'cs', method: 'llm_expand' }, guide_eval: { ds: 'eval' }, guide_narr: { ds: 'narr' } };

  function CsPage({ cities }) {
    // 每种生成方式各是各的任务、各存各的参数（服务端记住，下次打开按方式恢复）；资料目录共用
    const [mode, setMode] = useState('rewrite');
    const [pm, setPm] = useState(() => Object.fromEntries(Object.keys(CS_MODE_NAME).map((m) => [m, { ...CS_DEF }])));
    const [dataDir, setDataDir] = useState('');
    const p = { ...pm[mode], mode, data_dir: dataDir };
    const setP = (fn) => setPm((o) => ({ ...o, [mode]: (() => { const n = fn({ ...o[mode], mode, data_dir: dataDir }); delete n.mode; delete n.data_dir; return n; })() }));
    const [aiDef, setAiDef] = useState(null);
    const expand = p.mode === 'expand', guide = p.mode.startsWith('guide_'), scen = expand || guide;
    const [cleanOpen, setCleanOpen] = useState(false);
    useEffect(() => {
      Promise.all([api('/api/settings').catch(() => ({})), api('/api/cs/params').catch(() => ({}))]).then(([st, cp]) => {
        setAiDef({ model: st.ai_model, web: !!st.ai_web_search });
        setDataDir(cp.data_dir || st.cs_data_dir || '');
        const saved = cp.params || {};
        setPm((o) => Object.fromEntries(Object.keys(o).map((m) => {
          const x = { ...o[m], ...(saved[m] || {}) };
          for (const k of ['intent', 'topics', 'grade', 'kb']) if (typeof x[k] === 'string') x[k] = x[k].split(',').filter(Boolean);
          if (x.ai_web_search == null) x.ai_web_search = false;
          if (x.cot == null) x.cot = true;
          return [m, x];
        })));
      });
    }, []);
    const [runs] = usePoll(() => api('/api/cs/params').then((r) => r.running || {}), 3000);
    const [pv, setPv] = useState(null);
    const [pvBusy, setPvBusy] = useState(false);
    const [capOpen, setCapOpen] = useState(false);
    const [expOpen, setExpOpen] = useState(false);
    // 「可生成总量」里点「按这个设置」：切到对应生成方式，每单元版数 = 那一行的版数，本次最多 = 0（全部），范围清空 = 全部
    // 「可生成总量」里点「开始生成」：这种方式的参数改成 版数 = 卡片上的、本次最多 0（全部）、并发 = 弹窗里的、范围清空，然后直接开跑
    const startCap = async (list, workers) => {
      const started = [];
      for (const { mode: m, variants } of list) {
        const np = { ...pm[m], variants, limit: 0, workers, scenic: '', scenic_city: '', grade: [], topics: [], kb: [], only_approved: false,
          ...(m === 'rewrite' ? { data_type: '真实', split: 'train', intent: [] } : {}) };
        setPm((o) => ({ ...o, [m]: np }));
        const b = { ...np, mode: m, data_dir: dataDir, intent: (np.intent || []).join(','), topics: (np.topics || []).join(','), grade: (np.grade || []).join(','), kb: (np.kb || []).join(',') };
        try { const j = await post('/api/cs/start', b); started.push(`${CS_MODE_NAME[m]} #${j.id}`); } catch (e) { Toast.error(`${CS_MODE_NAME[m]}：${e.message}`); }
      }
      if (started.length) {
        Toast.success('已开始：' + started.join('、'));
        setMode(list[0].mode); setJobId(0); setCapOpen(false); refresh();
      }
    };
    const [jobId, setJobId] = useState(0);
    useEffect(() => { setJobId(0); }, [mode]);
    const [st, refresh] = usePoll(() => api(`/api/cs/state?mode=${mode}${jobId ? `&job_id=${jobId}` : ''}`), 1500, [jobId, mode]);
    const [bt, refreshBt] = usePoll(() => api('/api/cs/batches'), 10000);
    const [cur, setCur] = useState(0);
    const set = (k) => (v) => (k === 'data_dir' ? setDataDir(v) : k === 'mode' ? setMode(v) : setP((o) => ({ ...o, [k]: v })));
    const body = () => ({ ...p, intent: (p.intent || []).join(','), topics: (p.topics || []).join(','), grade: (p.grade || []).join(','), kb: (p.kb || []).join(',') });
    useEffect(() => { setPv(null); }, [p.mode]);
    const job = st && st.job, stats = (job && job.stats) || {};
    const running = job && ['queued', 'running'].includes(job.status);
    useEffect(() => { if (job && !running) refreshBt(); }, [job && job.id, job && job.status]); // 跑完立即刷新导出列表
    const doPreview = async () => {
      setPvBusy(true);
      try { setPv(await post('/api/cs/preview', body())); } catch (e) { Toast.error(e.message); }
      setPvBusy(false);
    };
    const start = async () => {
      try { const j = await post('/api/cs/start', body()); setJobId(j.id); Toast.success(`已开始 #${j.id}`); refresh(); } catch (e) { Toast.error(e.message); }
    };
    const stop = async () => { try { await post('/api/cs/stop', { job_id: job && job.id, mode }); Toast.info('正在停止…'); refresh(); } catch (e) { Toast.error(e.message); } };
    const loadMysql = async (batch) => {
      Modal.confirm({ title: `把 ${batch} 写入 MySQL？`, content: `写进 ${bt && bt.session_table} 和 ${bt && bt.turn_table}；同一会话重复写会覆盖，不会重复。`, okText: '写入', cancelText: '取消',
        onOk: async () => { try { const j = await post('/api/cs/load_mysql', { batch }); setJobId(j.id); refresh(); } catch (e) { Toast.error(e.message); } } });
    };
    const elapsed = job && job.started ? Math.max(0, Math.round(((job.finished ? new Date(job.finished.replace(' ', 'T')) : new Date()) - new Date(job.started.replace(' ', 'T'))) / 1000)) : 0;
    const speed = elapsed && job.done ? (job.done / elapsed * 60).toFixed(1) : null;
    const cols = [
      { title: '#', dataIndex: 'n', width: 56, render: (v) => html`<span className="num muted">${v}</span>` },
      { title: '状态', dataIndex: 'kind', width: 118, render: (v, r) => { const [c, t] = CS_KIND[v] || ['grey', v]; return html`<${Tag} color=${r.needs_review ? 'amber' : c} size="small">${r.needs_review ? '需复核' : t}<//>`; } },
      { title: '我们的景区 / 原始景点', dataIndex: 'scenic_name', render: (v, r) => html`<div className="cell-2"><div className="t ell">${v || '—'}</div>
          <div className="d ell">${r.attraction_name !== v ? r.attraction_name + ' · ' : ''}${r.intent || ''} · ${r.source_id}${r.variant > 1 ? ` · 第 ${r.variant} 版` : ''}</div></div>` },
      { title: '会话', dataIndex: 'session_id', width: 220, render: (v, r) => html`<div className="cell-2"><div className="num sm">${v || '—'}</div><div className="d">${r.turns ? r.turns + ' 条消息' : (r.summary || '')}</div></div>` },
      { title: '说明', dataIndex: 'flags', render: (v, r) => html`<div className="ell sm" style=${{ color: r.kind === 'skipped' ? '#8a8f99' : r.error ? '#c62828' : r.needs_review ? '#9a5b00' : undefined }} title=${r.error || v.join('；')}>${r.error || v.join('；') || '—'}</div>` },
      { title: '用时', dataIndex: 'elapsed', width: 64, align: 'right', render: (v) => html`<span className="num sm">${v != null ? v + 's' : ''}</span>` },
    ];
    const box = useRef(null); const h = useHeight(box);
    return html`<div className="page">
      <div className="row2 even" style=${{ flex: 'none' }}>
        <${Card} title="生成训练数据" help="客服对话两种方式 + 讲解两类任务，都以真实数据为依据：① 改写真实对话：把包里的原始客服问答交给大模型改写成在线客服会话，只用能对到我们已审核景区的；② 按景区数据扩展：事实全部取自景区表（票价、开放时间、地址、电话…），游客怎么问参考包里的真实对话，资料为空的主题不生成。讲解内容评价：按知识库（讲解包 / RedAttractionQA / 景区表）生成讲解员口述文字并故意放入可控问题，标准答案是错误清单、覆盖、分数；个性化讲解：合成游客画像，只用子景点知识写参考讲解词。AI 配置用设置页的（非流式、关闭深度思考）。输出字段和目标格式一致，多一个 source 可追溯。">
          <div className="form">
            <${Field} label="生成方式">
              <${RadioGroup} type="button" value=${p.mode} onChange=${(e) => set('mode')(e.target.value)}>
                ${Object.entries(CS_MODE_NAME).map(([m, n]) => html`<${Radio} key=${m} value=${m}>${n}${runs && runs[m] ? html` <span className="run-dot" title="运行中"></span>` : ''}<//>`)}
              <//>
              <span className="muted sm">${{ expand: '事实取自景区表，问法参考真实对话；约百万条', guide_eval: '讲解文字 + 标准答案（错误清单、覆盖、分数）', guide_narr: '合成游客画像 + 参考讲解词' }[p.mode] || '一通真实问答改写成几版会话；数量受原始对话限制'}</span>
            <//>
            <${Field} label=${expand ? '资料目录' : '原始数据'}><${Input} value=${p.data_dir} onChange=${set('data_dir')}
              placeholder=${expand ? '服务所在电脑上的目录：放客服对话包，以及（可选）景区讲解包、RiSAWOZ / CrossWOZ 的 train.json、RedAttractionQA_train.json，子目录也行'
                : '服务所在电脑上的目录，如 D:\\data\\文旅包\\data（含 dwd.dwd_cus_service_dialogue_df.csv）'} style=${{ flex: 1 }} />
              ${bt && bt.data_dir_default && p.data_dir !== bt.data_dir_default && html`<${Button} theme="borderless" onClick=${() => set('data_dir')(bt.data_dir_default)}>用仓库自带数据<//>`}<//>
            ${scen ? html`
            <${Field} label="景区范围">
              <${CitySelect} value=${p.scenic_city} onChange=${set('scenic_city')} cities=${cities} style=${{ width: 130 }} />
              <${Select} value=${p.grade} onChange=${set('grade')} multiple placeholder="全部等级" style=${{ width: 150 }} optionList=${CS_GRADES} showClear />
              <${Input} value=${p.scenic} onChange=${set('scenic')} placeholder="景区ID 或名称，逗号分隔（空 = 景区表全部）" style=${{ flex: 1, minWidth: 180 }} showClear />
              <${Checkbox} checked=${p.only_approved} onChange=${(e) => set('only_approved')(e.target.checked)}>只要已审核<//>
            <//>
            ${guide ? html`<${Field} label="知识来源"><${Select} value=${p.kb} onChange=${set('kb')} multiple placeholder="全部来源（讲解包、RedAttractionQA、景区表）" style=${{ flex: 1 }} optionList=${GD_KB} showClear /><//>`
              : html`<${Field} label="主题"><${Select} value=${p.topics} onChange=${set('topics')} multiple maxTagCount=${3} placeholder=${`全部主题（${CS_TOPICS.length} 类，* 为景区表没有资料、客服只引导不编答案）`} style=${{ flex: 1 }} optionList=${CS_TOPICS} showClear /><//>`}
            <${Field} label="数量">
              <span className="lbl">${guide ? (p.mode === 'guide_eval' ? '每条知识（不同问题组合）' : '每条知识（不同游客）') : '每个景区每个主题'}</span><${InputNumber} hideButtons value=${p.variants} onChange=${set('variants')} min=${1} max=${guide ? 50 : 20} style=${{ width: 80 }} suffix="版" />
              <span className="lbl">本次最多</span><${InputNumber} hideButtons value=${p.limit} onChange=${set('limit')} min=${0} style=${{ width: 120 }} suffix="条" />
              <span className="lbl">并发</span><${InputNumber} hideButtons value=${p.workers} onChange=${set('workers')} min=${1} max=${128} style=${{ width: 80 }} />
              <span className="muted sm">本次最多填 0 = 全部；并发只影响速度</span>
              <${Popover} trigger="click" position="bottomLeft" content=${html`<${ParamHelp} mode=${p.mode} />`}><a className="sm" style=${{ cursor: 'pointer' }}>参数说明</a><//>
            <//>` : html`
            <${Field} label="原始范围">
              <${Select} value=${p.data_type} onChange=${set('data_type')} style=${{ width: 110 }} optionList=${['真实', '改写', '合成', '真实,改写'].map((x) => ({ value: x, label: x }))} />
              <${Select} value=${p.split} onChange=${set('split')} style=${{ width: 130 }} optionList=${[{ value: 'train', label: '只用训练集' }, { value: 'all', label: '不限数据集' }]} />
              <${Select} value=${p.intent} onChange=${set('intent')} multiple maxTagCount=${2} placeholder="全部意图" style=${{ width: 240 }} optionList=${CS_INTENTS.map((x) => ({ value: x, label: x }))} showClear />
            <//>
            <${Field} label="我们的景区">
              <${CitySelect} value=${p.scenic_city} onChange=${set('scenic_city')} cities=${cities} style=${{ width: 140 }} />
              <${Input} value=${p.scenic} onChange=${set('scenic')} placeholder="景区ID 或名称，逗号分隔（空 = 全部已审核景区）" style=${{ flex: 1, minWidth: 220 }} showClear />
            <//>
            <${Field} label="数量">
              <span className="lbl">取</span><${InputNumber} hideButtons value=${p.limit} onChange=${set('limit')} min=${0} style=${{ width: 100 }} suffix="通" />
              <span className="lbl">每通改写</span><${InputNumber} hideButtons value=${p.variants} onChange=${set('variants')} min=${1} max=${10} style=${{ width: 90 }} suffix="版" />
              <span className="lbl">并发</span><${InputNumber} hideButtons value=${p.workers} onChange=${set('workers')} min=${1} max=${128} style=${{ width: 80 }} />
              <span className="muted sm">取 0 通 = 全部</span>
              <${Popover} trigger="click" position="bottomLeft" content=${html`<${ParamHelp} mode=${p.mode} />`}><a className="sm" style=${{ cursor: 'pointer' }}>参数说明</a><//>
            <//>`}
            <${Field} label="调用模型">
              <${Input} value=${p.ai_model} onChange=${set('ai_model')} placeholder=${aiDef ? `默认用设置页的：${aiDef.model}` : '模型 ID / 接入点 ID'} style=${{ flex: 1, minWidth: 180 }} showClear />
              <${Tooltip} content="生成训练数据一般不需要联网：事实都来自景区表 / 讲解资料；开了更慢、更贵，还可能把网上的说法带进来">
                <span style=${{ display: 'inline-flex', alignItems: 'center', gap: 6 }}><${Switch} size="small" checked=${p.ai_web_search} onChange=${set('ai_web_search')} />联网搜索</span><//>
              <span className="muted sm">只对本页任务生效，不改设置页${aiDef && aiDef.web ? '（设置页开着联网，本页默认关）' : ''}</span>
            <//>
            <${Field} label="选项">
              <span className="muted sm">数据只写 MySQL；参数按生成方式分别保存</span>
              ${!scen && html`<${Checkbox} checked=${p.allow_unmapped} onChange=${(e) => set('allow_unmapped')(e.target.checked)}>对不到我们景区的也生成<//>`}
              <${Tooltip} content="每条生成后再调一次模型，按标注规则写「感知 + 五步推理」（ai-label/2.0 标准 JSON），程序校验，不通过的标需复核；导出里选「标准 JSON / 微调样本」">
                <${Checkbox} checked=${p.cot !== false} onChange=${(e) => set('cot')(e.target.checked)}>附带多模态思维链<//><//>
              <span style=${{ flex: 1 }}></span>
              <${Button} onClick=${() => setCapOpen(true)} icon=${html`<${Ic.IconHistogram} />`}>可生成总量<//>
              <${Button} onClick=${doPreview} loading=${pvBusy} icon=${html`<${Ic.IconSearch} />`}>预估（不调模型）<//>
              ${running ? html`<${Button} type="danger" theme="solid" icon=${html`<${Ic.IconStop} />`} onClick=${stop} disabled=${job.cancel}>停止<//>`
                : html`<${Button} theme="solid" icon=${html`<${Ic.IconPlay} />`} onClick=${start}>开始生成<//>`}
            <//>
          </div>
        <//>
        <${Card} title=${job ? `#${job.id} ${job.type_name}` : '进度'} extra=${job && jobTag(job.status)} bodyClass="scroll">
          ${job ? html`<div>
            <div style=${{ display: 'flex', alignItems: 'center', gap: 12 }}>
              <${Progress} percent=${job.total ? pct(job.done, job.total) : 0} showInfo=${false} style=${{ flex: 1, margin: 0, height: 10 }} stroke="#6c4dff" />
              <b className="num">${fmt(job.done)} / ${fmt(job.total)}</b>
            </div>
            <div className="cs-stats">
              <span><em>成功</em><b>${fmt(stats.ok || 0)}</b></span><span className="warn"><em>需复核</em><b>${fmt(stats.review || 0)}</b></span>
              <span><em>跳过·非本景区</em><b>${fmt(stats.skipped || 0)}</b></span><span className="warn"><em>不合格</em><b>${fmt(stats.rejected || 0)}</b></span><span className="bad"><em>调用失败</em><b>${fmt(stats.failed || 0)}</b></span>
              ${stats.cancelled ? html`<span><em>停止未处理</em><b>${fmt(stats.cancelled)}</b></span>` : ''}
              <span><em>用时</em><b>${elapsed}s</b></span>${speed && html`<span><em>速度</em><b>${speed}</b> 条/分</span>`}
            </div>
            ${job.error && html`<${Banner} type="danger" closeIcon=${null} description=${job.error} style=${{ marginTop: 8 }} />`}
            ${(stats.out || (job.result && job.result.out)) && html`<div className="muted sm" style=${{ marginTop: 6 }}>输出目录：${stats.out || job.result.out}</div>`}
          </div>` : html`<div className="muted">还没有任务。先「预估」看看能用多少，再「开始生成」。</div>`}
          <${WatermarkLine} ds=${WM_DS[mode]} tick=${job ? `${job.id}-${job.status}` : ''} />
          ${pv && (pv.mode || '').startsWith('guide_') && html`<div className="cs-pv">
            <div className="hd2">预估（${pv.task_name}）：<b>${fmt(pv.scenics)}</b> 个景区、<b>${fmt(pv.units)}</b> 条知识 × ${pv.variants} 版 = 最多 <b>${fmt(pv.total)}</b> 条；
              本次 <b>${fmt(pv.this_run)}</b> 条，${p.workers} 并发约 <b>${dur(pv.this_run / (p.workers * 5))}</b>
              ${pv.sample && html`<${Popover} trigger="click" position="bottomLeft" content=${html`<div style=${{ width: 520, maxHeight: 380, overflow: 'auto', padding: '8px 12px', fontSize: 12.5, lineHeight: 1.7 }}>
                <b>${pv.sample.spot}</b> <span className="muted">${pv.sample.kind}</span>${pv.sample.facts.map((x, i) => html`<div key=${i}>${x}</div>`)}</div>`}>
                <a style=${{ marginLeft: 6 }}>看一条知识</a><//>`}</div>
            <div className="cs-sc">${pv.by_kb.map((x) => html`<span key=${x.kb} className="chip2">${x.name}<b>${fmt(x.units)}</b></span>`)}</div>
            <div className="muted sm" style=${{ marginTop: 6 }}>${p.mode === 'guide_eval' ? '每版随机放 0～3 处问题（年代 / 数字 / 结构材质错误、无依据说法、夸大），约 20% 不放，作为合格样本；分数和结论按固定规则算。'
              : '每版换一个合成游客（客群、年龄、客源地、兴趣前后一致）和任务参数（字数上限、风格、位置）；禁忌按知识内容给，参观须知只用景区表里真实有的。'}</div>
          </div>`}
          ${pv && pv.mode === 'expand' && html`<div className="cs-pv">
            <div className="hd2">预估：<b>${fmt(pv.scenics)}</b> 个景区、<b>${fmt(pv.pairs)}</b> 个（景区, 主题）有资料 × ${pv.variants} 版 = 最多 <b>${fmt(pv.total)}</b> 条；
              本次 <b>${fmt(pv.this_run)}</b> 条，${p.workers} 并发约 <b>${dur(pv.this_run / (p.workers * 5))}</b>
              <span className="muted">（按每个并发约 5 条/分估，实际看模型速度和账号限额）</span>
              ${pv.sample && html`<${Popover} trigger="click" position="bottomLeft" content=${html`<div style=${{ width: 560, maxHeight: 420, overflow: 'auto', padding: '8px 12px', fontSize: 12.5, lineHeight: 1.7 }}>
                <b>${pv.sample.scenic_name}</b> <span className="muted">${pv.sample.scenic_id} · ${pv.sample.city}</span>
                ${Object.entries(pv.sample.topics).map(([t, f]) => html`<div key=${t} style=${{ marginTop: 6 }}><b>${t}</b>：${Object.entries(f).map(([k, v]) => `${k} ${v}`).join('；')}</div>`)}</div>`}>
                <a style=${{ marginLeft: 6 }}>看一个景区的资料</a><//>`}</div>
            <div className="cs-sc">${pv.by_topic.map((x) => html`<span key=${x.topic} className="chip2">${x.name}<b>${fmt(x.scenics)}</b></span>`)}</div>
            ${pv.sources && html`<div className="muted sm" style=${{ marginTop: 6 }}>
              资料目录里找到：景区讲解包 <b>${fmt(pv.sources.guide_units)}</b> 条讲解 · RedAttractionQA 对到景区 <b>${fmt(pv.sources.red_units)}</b> 组（共 ${fmt(pv.sources.red)} 条问答）
              · 问法参考 RiSAWOZ / CrossWOZ 景点对话 <b>${fmt(Object.values(pv.sources.woz || {}).reduce((a, b) => a + b, 0))}</b> 条次</div>`}
            <div className="muted sm" style=${{ marginTop: 6 }}>数字 = 这个主题有资料的景区数（景点讲解为讲解资料条数）；资料为空的不生成。先每个（景区, 主题）出第 1 版，再出第 2 版……，中途停下覆盖面也最广；再次开始接着跑，不重复。</div>
          </div>`}
          ${pv && !pv.mode && html`<div className="cs-pv">
            <div className="hd2">预估：原始 <b>${fmt(pv.source_total)}</b> 通符合条件，其中对到我们 <b>${fmt(pv.scenics)}</b> 个景区的 <b>${fmt(pv.usable)}</b> 通可用
              <span className="muted">（意图：${pv.by_intent.slice(0, 6).map(([k, v]) => `${k} ${v}`).join(' · ')}）</span>
              ${pv.excluded_other ? html`<div className="muted sm" style=${{ marginTop: 4 }}>已排除 <b>${fmt(pv.excluded_other)}</b> 通问到同城别的景点的（不是在问这个景区）
                <${Popover} trigger="click" position="bottomLeft" content=${html`<div style=${{ width: 520, maxHeight: 360, overflow: 'auto', padding: '8px 12px', fontSize: 12.5, lineHeight: 1.7 }}>
                  ${pv.excluded_examples.map((x) => html`<div key=${x.dialogue_id}><b>${x.scenic_name}</b> ← 问到「${x.other}」：<span className="muted">${x.question}</span></div>`)}</div>`}>
                  <a style=${{ marginLeft: 6 }}>看例子</a><//></div>` : ''}
              ${pv.excluded_offtopic ? html`<div className="muted sm" style=${{ marginTop: 4 }}>已排除 <b>${fmt(pv.excluded_offtopic)}</b> 通问机票 / 火车票等别的业务的（换成景区问题就得编答案）
                <${Popover} trigger="click" position="bottomLeft" content=${html`<div style=${{ width: 520, maxHeight: 360, overflow: 'auto', padding: '8px 12px', fontSize: 12.5, lineHeight: 1.7 }}>
                  ${pv.offtopic_examples.map((x) => html`<div key=${x.dialogue_id}><b>${x.scenic_name}</b> ← 问「${x.other}」：<span className="muted">${x.question}</span></div>`)}</div>`}>
                  <a style=${{ marginLeft: 6 }}>看例子</a><//></div>` : ''}</div>
            <div className="cs-sc">${pv.by_scenic.slice(0, 40).map((x) => html`<${Tooltip} key=${x.scenic_id || 'none'} content=${`原始景点：${x.spots.join('、')}`}>
              <span className="chip2" onClick=${() => x.scenic_id && go('data', { q: x.scenic_id })}>${x.scenic_name}<b>${x.n}</b></span><//>`)}</div>
          </div>`}
        <//>
      </div>
      <div className="row2 fill">
        <${Card} title="处理记录" sub=${st ? `本次任务最近 ${fmt(st.total_items)} 条 · 点一行看数据交换` : ''} bodyClass="flush"
          help="这里是正在跑 / 刚跑完的任务在内存里的处理过程（最多 1000 条），服务重启后就没了。已生成的数据都写进了 MySQL，到「数据查看」看全部、筛选和导出。"
          extra=${html`<div style=${{ display: 'flex', gap: 8, alignItems: 'center' }}>${st && st.history && st.history.length > 1 && html`<${Select} size="small" value=${job && job.id} style=${{ width: 220 }} onChange=${setJobId}
            optionList=${st.history.map((x) => ({ value: x.id, label: `#${x.id} ${x.type_name} · ${(x.started || x.created || '').slice(5, 16)}` }))} />`}
            <${Button} size="small" theme="solid" icon=${html`<${Ic.IconArticle} />`} onClick=${() => go('td', CS_TD[mode])}>查看已生成数据<//>
            <${Button} size="small" icon=${html`<${Ic.IconDownload} />`} onClick=${() => setExpOpen(true)}>导出数据<//>
            <${Button} size="small" type="danger" theme="light" icon=${html`<${Ic.IconDelete} />`} onClick=${() => setCleanOpen(true)}>清理数据<//></div>`}>
          <div className="fill" ref=${box}>${h > 0 && html`<${Table} size="small" columns=${cols} dataSource=${(st && st.items) || []} rowKey="n" pagination=${false}
            scroll=${{ y: h - 41 }} empty=${html`<${Empty} description=${html`<span>本次还没有处理记录。之前生成的数据在 <a onClick=${() => go('td', CS_TD[mode])}>数据查看</a> 里</span>`} />`} onRow=${(r) => ({ onClick: () => setCur(r.n), style: { cursor: 'pointer' } })} />`}</div>
        <//>
        <div className="page" style=${{ gap: 14 }}>
          <${Card} title="日志" className="fill" bodyClass="flush">
            <div style=${{ flex: 1, minHeight: 0, padding: '0 16px 14px', display: 'flex' }}><${LogBox} lines=${job && job.log} style=${{ flex: 1 }} /></div>
          <//>
        </div>
      </div>
      <${CsItemSheet} jobId=${job && job.id} n=${cur} onClose=${() => setCur(0)} />
      <${SideSheet} visible=${expOpen} onCancel=${() => setExpOpen(false)} closeOnEsc width=${560} title="导出数据"
      >
            <div className="muted sm" style=${{ marginBottom: 10, lineHeight: 1.7 }}>${'从 MySQL 导出：按条件从表里导出（智能客服两张表、讲解两张表）。批次文件：每次生成按日期放在 out/ 下；dialogs = 样本，mapping = 对照表，*_extract = 用到的原始资料。'}
              <a style=${{ marginLeft: 8 }} onClick=${refreshBt}>刷新批次</a></div>
            <${Tabs} type="button" size="small" defaultActiveKey="db">
            <${TabPane} tab="从 MySQL 导出" itemKey="db"><div style=${{ paddingTop: 10 }}><${CsExportDb} cities=${cities} bt=${bt} /></div><//>
            <${TabPane} tab=${`批次文件${bt ? ` ${bt.items.length}` : ''}`} itemKey="files"><div style=${{ paddingTop: 6 }}>
            ${bt && bt.items.length ? bt.items.map((b) => html`<div className="cs-batch" key=${b.name}>
              <div className="t"><b>${b.name}</b><${Tag} size="small" color=${{ expand: 'violet', guide_eval: 'orange', guide_narr: 'green' }[b.mode] || 'blue'}>${{ expand: '扩展', guide_eval: '讲解评价', guide_narr: '个性化讲解' }[b.mode] || '改写'}<//>
                <span className="muted">${b.mtime} · 会话 ${fmt(b.files['dialogs.jsonl'] || 0)} · 需复核 ${b.review == null ? '—' : fmt(b.review)}${b.files['rejected.jsonl'] ? ` · 不合格/失败 ${b.files['rejected.jsonl']}` : ''}</span></div>
              <div className="links">
                <a href=${`/api/cs/download?batch=${b.name}&file=dialogs_l1.jsonl`}>标注交付 L1</a>
                <a href=${`/api/cs/download?batch=${b.name}&file=provenance.jsonl`}>溯源 sidecar</a>
                <a href=${`/api/cs/download?batch=${b.name}&file=dialogs.jsonl`}>完整 JSONL</a>
                <a href=${`/api/cs/download?batch=${b.name}&file=dialogs.json`}>会话 JSON</a>
                <a href=${`/api/cs/download?batch=${b.name}&file=dialogs.jsonl&only=ok`}>只要合格</a>
                <a href=${`/api/cs/download?batch=${b.name}&file=dialogs.jsonl&only=review`}>只要需复核</a>
                <a href=${`/api/cs/download?batch=${b.name}&file=mapping.csv`}>对照表 CSV</a>
                <a href=${`/api/cs/download?batch=${b.name}&file=source_extract.jsonl`}>${b.mode === 'expand' ? '参考的真实对话' : '原始数据'}</a>
                ${b.files['scenic_extract.jsonl'] ? html`<a href=${`/api/cs/download?batch=${b.name}&file=scenic_extract.jsonl`}>用到的景区表行</a>` : ''}
                ${b.files['rejected.jsonl'] ? html`<a href=${`/api/cs/download?batch=${b.name}&file=rejected.jsonl`}>不合格/失败</a>` : ''}
                <a onClick=${() => loadMysql(b.name)}>写入 MySQL</a>
              </div></div>`) : html`<div className="muted">还没有批次文件（out/ 目录下）。数据写进了 MySQL 的，用「从 MySQL 导出」。</div>`}
            </div><//>
            <//>
          <//>
      ${cleanOpen && html`<${DataClean} initial=${CS_DS[mode]} onClose=${() => setCleanOpen(false)} onDone=${() => { setJobId(0); setCur(0); refresh(); refreshBt(); }} />`}
      ${capOpen && html`<${CsCapacity} visible=${capOpen} onClose=${() => setCapOpen(false)} dataDir=${p.data_dir} onStart=${startCap} runs=${runs} />`}
    </div>`;
  }

  // ------------------------------------------------------------ 任务中心
  function JobsPage({ query, cities }) {
    const [jobs, refresh] = usePoll(() => api('/api/jobs'), 2500);
    const [sel, setSel] = useState(query.id ? Number(query.id) : null);
    const selId = sel || (jobs && jobs[0] && jobs[0].id);
    const [detail] = usePoll(() => (selId ? api(`/api/jobs/${selId}?tail=500`) : null), 2000, [selId]);
    const [ar, setAr] = useState({ city: '', grade: '', q: '', limit: 0, spots: false, cache_only: false, dry_run: false, use_ai: true });
    const [im, setIm] = useState({ city: '', grade: '', q: '', max_pages: 20, max_images: 300, empty_pages: 10, refresh: false });
    const submit = async (type, params) => {
      try { const j = await post('/api/jobs', { type, params }); Toast.success(`已提交任务 #${j.id}`); setSel(j.id); refresh(); } catch (e) { Toast.error(e.message); }
    };
    const cancel = async (id) => { try { await post(`/api/jobs/${id}/cancel`); refresh(); } catch (e) { Toast.error(e.message); } };
    const sa = (k) => (v) => setAr((o) => ({ ...o, [k]: v }));
    const si = (k) => (v) => setIm((o) => ({ ...o, [k]: v }));
    const cols = [
      { title: '#', dataIndex: 'id', width: 50 },
      { title: '类型', dataIndex: 'type_name', width: 110, render: (v) => html`<span className="nw">${v}</span>` },
      { title: '状态', dataIndex: 'status', width: 90, render: jobTag },
      { title: '进度', dataIndex: 'done', width: 160, render: (v, r) => html`<div style=${{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <${Progress} percent=${r.total ? pct(v, r.total) : r.status === 'done' ? 100 : 0} showInfo=${false} size="small" style=${{ flex: 1, margin: 0 }} />
          <span className="nw muted">${v}/${r.total || '?'}</span></div>` },
      { title: '开始', dataIndex: 'started', width: 110, render: (v, r) => html`<span className="nw">${(v || r.created || '').slice(5, 16)}</span>` },
      { title: '最新', dataIndex: 'last', render: (v) => html`<${Text} type="tertiary" size="small" ellipsis=${{ showTooltip: true }} style=${{ width: 300 }}>${(v || '').slice(9)}<//>` },
      { title: '', dataIndex: 'op', width: 70, render: (v, r) => (['queued', 'running'].includes(r.status)
        ? html`<${Button} size="small" type="danger" theme="borderless" onClick=${(e) => { e.stopPropagation(); cancel(r.id); }}>取消<//>` : null) },
    ];
    const box = useRef(null); const h = useHeight(box);
    return html`<div className="page">
      <div className="row2 even" style=${{ flex: 'none' }}>
        <${Card} title="自动审核" help="名称一致且（地址相近 / 门牌一致 / 同省市区）的直接通过；规则判不了的交给 AI（在「设置」里开启并填 Key），AI 有把握的也通过，备注以「AI审核：」开头，最后在核对页筛「AI 通过（待复核）」复核。通过后自动排进图片采集；拿不准的留给人工。试运行只看结果不写库。">
          <div className="form">
            <${Field} label="范围">
              <${CitySelect} value=${ar.city} onChange=${sa('city')} cities=${cities} style=${{ width: 130 }} />
              <${Input} value=${ar.grade} onChange=${sa('grade')} placeholder="等级，如 5A,4A" style=${{ width: 140 }} showClear />
              <${Input} value=${ar.q} onChange=${sa('q')} placeholder="景区名 / ID" style=${{ width: 160 }} showClear />
            <//>
            <${Field} label="数量">
              <span className="lbl">最多</span><${InputNumber} hideButtons value=${ar.limit} onChange=${sa('limit')} min=${0} style=${{ width: 110 }} suffix="个景区" />
              <span className="lbl">0 = 不限</span>
            <//>
            <${Field} label="选项">
              <${Checkbox} checked=${ar.spots} onChange=${(e) => sa('spots')(e.target.checked)}>再搜核心景点<//>
              <${Checkbox} checked=${ar.cache_only} onChange=${(e) => sa('cache_only')(e.target.checked)}>只用缓存<//>
              <${Checkbox} checked=${ar.dry_run} onChange=${(e) => sa('dry_run')(e.target.checked)}>试运行<//>
              <${Checkbox} checked=${ar.use_ai} onChange=${(e) => sa('use_ai')(e.target.checked)}>规则判不了的交给 AI<//>
              <span style=${{ flex: 1 }}></span>
              <${Button} theme="solid" icon=${html`<${Ic.IconPlay} />`} onClick=${() => submit('auto_review', ar)}>开始<//>
            <//>
          </div>
        <//>
        <${Card} title="采集点评图片" help="已审核景区保留的 POI；采过的自动跳过，没有图片的记为「无图」立即换下一个。数字填 0 表示不限。">
          <div className="form">
            <${Field} label="范围">
              <${CitySelect} value=${im.city} onChange=${si('city')} cities=${cities} style=${{ width: 130 }} />
              <${Input} value=${im.grade} onChange=${si('grade')} placeholder="等级" style=${{ width: 110 }} showClear />
              <${Input} value=${im.q} onChange=${si('q')} placeholder="景区名 / ID" style=${{ width: 160 }} showClear />
            <//>
            <${Field} label="每个 POI">
              <span className="lbl">最多</span><${InputNumber} hideButtons value=${im.max_pages} onChange=${si('max_pages')} min=${1} style=${{ width: 96 }} suffix="页" />
              <${InputNumber} hideButtons value=${im.max_images} onChange=${si('max_images')} min=${0} style=${{ width: 106 }} suffix="张" />
              <span className="lbl">连续</span><${InputNumber} hideButtons value=${im.empty_pages} onChange=${si('empty_pages')} min=${0} style=${{ width: 96 }} suffix="页" />
              <span className="lbl">无新图换下一个</span>
            <//>
            <${Field} label="选项">
              <${Checkbox} checked=${im.refresh} onChange=${(e) => si('refresh')(e.target.checked)}>已采过的也重采<//>
              <span style=${{ flex: 1 }}></span>
              <${Button} theme="solid" icon=${html`<${Ic.IconPlay} />`} onClick=${() => submit('images', im)}>开始<//>
            <//>
          </div>
        <//>
      </div>
      <div className="row2 even fill">
        <${Card} title="任务" sub=${jobs ? `共 ${jobs.length} 个` : ''} bodyClass="flush">
          <div className="fill" ref=${box}>${h > 0 && html`<${Table} size="small" columns=${cols} dataSource=${jobs || []} rowKey="id" pagination=${false}
            scroll=${{ y: h - 41 }} loading=${!jobs} empty=${html`<${Empty} description="还没有任务" />`}
            onRow=${(r) => ({ onClick: () => setSel(r.id), style: { cursor: 'pointer', background: r.id === selId ? 'var(--semi-color-primary-light-default)' : undefined } })} />`}</div>
        <//>
        <${Card} title=${detail ? `日志 #${detail.id} ${detail.type_name}` : '日志'} extra=${detail && jobTag(detail.status)} bodyClass="flush">
          <div style=${{ flex: 1, minHeight: 0, padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
            ${detail && detail.type === 'images' && detail.status === 'running' && html`<${CrawlNowForJob} jobId=${detail.id} />`}
            <${LogBox} lines=${detail && detail.log} style=${{ flex: 1, minHeight: 0 }} />
          </div>
        <//>
      </div>
    </div>`;
  }

  function CrawlNowForJob({ jobId }) {
    const [d, refresh] = usePoll(() => api('/api/crawl'), 2000);
    const a = ((d && d.active) || []).filter((x) => x.source === 'job' && x.job_id === jobId);
    return html`<${CrawlNow} active=${a} refresh=${refresh} empty="正在切换 POI…" />`;
  }

  // ------------------------------------------------------------ 设置
  /** AI 调用记录：每次调用的结果 / 失败原因 / 用时 / request id；完整日志在 logs/ai_calls.jsonl */
  function AILog() {
    const [d, refresh] = usePoll(() => api('/api/ai/log?limit=200'), 5000);
    const [cur, setCur] = useState(null);
    const box = useRef(null); const h = useHeight(box);
    const items = (d && d.items) || [];
    const cols = [
      { title: '时间', dataIndex: 'time', width: 120, render: (v) => html`<span className="num nw sm">${(v || '').slice(5)}</span>` },
      { title: '景区', dataIndex: 'scenic_name', width: 200, render: (v, r) => html`<div className="cell-2"><div className="t ell">${v || r.scenic_id || '—'}</div>
          <div className="d">${r.model || ''}${r.thinking ? ' · 思考' : ''}${r.web_search ? ' · 联网' : ''}${r.items != null ? ` · ${r.items} 个候选` : ''}</div></div>` },
      { title: '结果', dataIndex: 'ok', width: 70, render: (v) => (v ? html`<${Tag} color="green" size="small">成功<//>` : html`<${Tag} color="red" size="small">失败<//>`) },
      { title: '用时', dataIndex: 'elapsed', width: 64, align: 'right', render: (v) => html`<span className="num sm">${v != null ? v + 's' : '—'}</span>` },
      { title: '说明', dataIndex: 'error', render: (v, r) => html`<div className=${'ell sm ' + (r.ok ? 'muted' : '')} style=${{ color: r.ok ? undefined : '#c62828' }}
          title=${v || r.summary || ''}>${r.ok ? `${r.approve ? '可通过' : '拿不准'} · 置信度 ${Number(r.confidence || 0).toFixed(2)} · ${r.summary || r.raw || ''}` : v}</div>` },
    ];
    return html`<${Card} title="AI 调用记录" sub=${items.length ? `最近 ${items.length} 次` : ''} className="fill" bodyClass="flush"
        help=${`每次调用 AI 的结果都会记下来（成功 / 失败原因 / 用时 / request id / 返回片段），点一行看详情。完整日志：${(d && d.file) || 'logs/ai_calls.jsonl'}`}
        extra=${html`<${Button} size="small" icon=${html`<${Ic.IconRefresh} />`} onClick=${refresh} />`}>
      <div className="fill" ref=${box} style=${{ minHeight: 160 }}>${h > 0 && html`<${Table} size="small" columns=${cols} dataSource=${items}
        rowKey=${(r) => (r.time || '') + (r.scenic_id || '') + (r.elapsed || '')} pagination=${false} scroll=${{ y: h - 41 }}
        onRow=${(r) => ({ onClick: () => setCur(r), style: { cursor: 'pointer' } })} empty=${html`<${Empty} description="还没有调用过 AI" />`} />`}</div>
      <${Modal} title="AI 调用详情" visible=${!!cur} onCancel=${() => setCur(null)} footer=${null} width=${720}>
        ${cur && html`<pre className="log" style=${{ maxHeight: 480 }}>${JSON.stringify(cur, null, 2)}</pre>`}
      <//>
    <//>`;
  }

  /** 服务用的浏览器：是什么、运行多久、下次定时重建；可立即重启 */
  function BrowserCard({ st, set }) {
    const [b, refresh] = usePoll(() => api('/api/browser'), 3000);
    const dur = (sec) => (sec == null ? '—' : sec >= 3600 ? `${Math.floor(sec / 3600)} 小时 ${Math.floor((sec % 3600) / 60)} 分` : `${Math.floor(sec / 60)} 分 ${Math.floor(sec % 60)} 秒`);
    const restart = async () => { try { const r = await post('/api/browser/restart'); Toast.info(r.message); refresh(); } catch (e) { Toast.error(e.message); } };
    const ua = (b && b.user_agent) || '';
    const ver = (ua.match(/(Chrome|Edg|HeadlessChrome)\/([\d.]+)/) || [])[0] || '';
    return html`<${Card} title="浏览器" sub=${b ? (b.restarting ? '重建中…' : b.running ? '运行中' : '未启动') : ''} style=${{ flex: 'none' }}
        help="服务自己开的浏览器：核对搜索、边核对边采集、批量任务都用它（各用一个标签页）。重建 = 关掉整个浏览器、下次用到时重新启动；用户目录不变，携程登录状态保留。重建前会等正在搜索 / 正在采的那个 POI 做完（最多 5 分钟）。"
        extra=${html`<${Button} size="small" icon=${html`<${Ic.IconRefresh} />`} loading=${b && b.restarting} onClick=${restart}>立即重启<//>`}>
      ${b && html`<div className="kv sm">
        <span>类型</span><div>${b.kind}${b.headless ? '（无界面）' : ''}${ver ? ` · ${ver}` : ''}</div>
        <span>用户目录</span><div className="ell" title=${b.profile}>${b.profile}</div>
        <span>运行</span><div>${b.running ? `已运行 ${dur(b.now - b.started_at)} · ${b.tabs} 个标签页 · ${b.in_use ? `${b.in_use} 个操作在用` : '空闲'}` : '未启动（用到时自动启动）'}</div>
        <span>定时重建</span><div>${b.restart_min > 0 ? (b.next_restart ? `下次在 ${dur(Math.max(0, b.next_restart - b.now))} 后` : '浏览器启动后开始计时') : '已关闭'} · 已重建 ${b.restarts} 次${b.last_restart_reason ? `（最近：${b.last_restart_reason}）` : ''}</div>
      </div>`}
      <div className="form" style=${{ gridTemplateColumns: '96px minmax(0, 1fr)', marginTop: 10 }}>
        <${Field} label="自动重建"><span className="lbl">每</span><${InputNumber} hideButtons value=${st.browser_restart_min} onChange=${set('browser_restart_min')} min=${0} style=${{ width: 100 }} suffix="分钟" />
          <span className="lbl">重建一次（0 = 不自动），改完点下面的「保存」</span><//>
      </div>
    <//>`;
  }

  function SettingsPage({ refreshHealth }) {
    const [st, setSt] = useState(null);
    const [key, setKey] = useState('');
    const [busy, setBusy] = useState(false);
    const [test, setTest] = useState(null);
    const load = async () => { try { setSt(await api('/api/settings')); } catch (e) { Toast.error(e.message); } };
    useEffect(() => { load(); }, []);
    if (!st) return html`<div className="page"><${Spin} /></div>`;
    const set = (k) => (v) => setSt((o) => ({ ...o, [k]: v }));
    const sw = (k) => html`<${Switch} checked=${!!st[k]} onChange=${set(k)} />`;
    const AI_FIELDS = ['ai_enabled', 'ai_base_url', 'ai_model', 'ai_web_search', 'ai_max_keyword', 'ai_min_confidence', 'ai_auto_approve', 'ai_timeout_s', 'ai_thinking', 'ai_mode'];
    const save = async () => {
      setBusy(true);
      try {
        const body = {};
        for (const k of [...AI_FIELDS, 'reviewer', 'throttle_ms', 'auto_search', 'auto_keep_similar', 'auto_approve', 'auto_approve_delay_ms', 'idle_skip',
          'idle_skip_sec', 'search_more', 'search_core_spots', 'max_extra', 'auto_address', 'auto_collect', 'collect_max_pages', 'collect_max_images',
          'collect_empty_pages', 'collect_limit_streak', 'collect_cooldown_min', 'collect_daily_poi_cap', 'browser_restart_min']) body[k] = st[k];
        if (key.trim()) body.ai_api_key = key.trim();
        const r = await post('/api/settings', body);
        setSt(r); setKey('');
        window.dispatchEvent(new CustomEvent('hq:prefs', { detail: r })); // 核对面板立即用上新设置
        Toast.success('已保存'); refreshHealth && refreshHealth();
      } catch (e) { Toast.error(e.message); }
      setBusy(false);
    };
    const clearKey = async () => {
      try { const r = await post('/api/settings', { ai_api_key: '__clear__' }); setSt(r); window.dispatchEvent(new CustomEvent('hq:prefs', { detail: r })); Toast.success('已清除'); } catch (e) { Toast.error(e.message); }
    };
    const runTest = async () => {
      setTest({ loading: true });
      const body = {}; for (const k of AI_FIELDS) body[k] = st[k];
      if (key.trim()) body.ai_api_key = key.trim();
      try { setTest(await post('/api/ai/test', body)); } catch (e) { setTest({ ok: false, error: e.message }); }
    };
    const keyHint = st.ai_key_set ? `已设置（${st.ai_api_key || 'config.yaml'}，来自${st.ai_key_source || '设置页'}）；留空表示不修改` : '填写火山方舟 API Key（也可写进 config.local.yaml 的 llm.api_key，或环境变量 ARK_API_KEY）';
    return html`<div className="page">
      <div className="row2" style=${{ gridTemplateColumns: 'minmax(0, 1.15fr) minmax(0, 1fr)', flex: 1 }}>
        <div className="page" style=${{ gap: 14 }}>
        <div className="muted sm" style=${{ margin: '-4px 0 -6px 4px' }}>设置保存在：${st.settings_storage || '—'}${(st.settings_storage || '').startsWith('MySQL') ? '（删除浏览器目录也不会丢）' : '（连不上数据库，暂存文件）'}</div>
        <${Card} title="AI 判断" sub=${st.ai_enabled ? (st.ai_key_set ? '已启用' : '已启用，缺 API Key') : '未启用'} bodyClass="scroll" style=${{ flex: 'none', maxHeight: '62%' }}
          help="规则判不了的景区（名称不一致、同名不同区、地址对不上…），把景区名称 / 别名 / 省市区 / 地址 / 坐标 / 核心景点和携程候选的名称 / 类型 / 城市区县 / 地址 / 距离发给大模型，判断每个 POI 是否属于这个景区。有把握（置信度达到下限）就自动保留并通过，备注以「AI审核：」开头，最后在核对页筛「AI 通过（待复核）」由人复核。结果按景区缓存，不重复调用。">
          <div className="form" style=${{ gridTemplateColumns: '96px minmax(0, 1fr)' }}>
            <${Field} label="启用">${sw('ai_enabled')}<span className="lbl">核对页搜完自动调用；任务中心的批量自动审核也会用</span><//>
            <${Field} label="判断范围"><${Select} value=${st.ai_mode || 'all'} onChange=${set('ai_mode')} style=${{ width: 420 }} optionList=${[
              { value: 'all', label: '每个景区都过 AI，判完直接审核完成（推荐，全程自动）' },
              { value: 'fallback', label: '只在规则判不了时用 AI，有把握才通过' }]} /><//>
            <${Field} label="接口地址"><${Input} value=${st.ai_base_url} onChange=${set('ai_base_url')} placeholder=${st.ai_defaults.ai_base_url} style=${{ flex: 1 }} /><//>
            <${Field} label="模型"><${Input} value=${st.ai_model} onChange=${set('ai_model')} placeholder=${st.ai_defaults.ai_model} style=${{ flex: 1 }} /><//>
            <${Field} label="API Key">
              <${Input} mode="password" value=${key} onChange=${setKey} placeholder=${keyHint} style=${{ flex: 1 }} autoComplete="new-password" />
              ${st.ai_key_set && st.ai_key_source === '设置页' && html`<${Button} type="danger" theme="borderless" onClick=${clearKey}>清除<//>`}
            <//>
            <${Field} label="联网搜索">${sw('ai_web_search')}<span className="lbl">让模型先上网查（web_search），更准但更慢、费用更高；最多</span>
              <${InputNumber} hideButtons value=${st.ai_max_keyword} onChange=${set('ai_max_keyword')} min=${1} max=${10} disabled=${!st.ai_web_search} style=${{ width: 90 }} suffix="个词" /><//>
            <${Field} label="深度思考">${sw('ai_thinking')}<span className="lbl">默认关闭（请求带 thinking: disabled），更快更省；输出固定非流式（stream: false），一次拿完整结果</span><//>
            <${Field} label="自动完成">${sw('ai_auto_approve')}<span className="lbl">${(st.ai_mode || 'all') === 'all' ? 'AI 判完自动审核完成（是这个景区就自动保留，不是也完成）；只保留置信度 ≥' : '置信度 ≥'}</span>
              <${InputNumber} hideButtons value=${st.ai_min_confidence} onChange=${set('ai_min_confidence')} min=${0.5} max=${1} step=${0.05} precision=${2} style=${{ width: 90 }} />
              <span className="lbl">${(st.ai_mode || 'all') === 'all' ? '的 POI；之后在「AI 通过（待复核）」里人工复核' : '时自动保留并审核通过；低于这个只打标签、留给人'}</span><//>
            <${Field} label="超时"><${InputNumber} hideButtons value=${st.ai_timeout_s} onChange=${set('ai_timeout_s')} min=${10} max=${300} style=${{ width: 100 }} suffix="秒" /><//>
            <${Field} label="">
              <${Button} onClick=${runTest} loading=${test && test.loading} icon=${html`<${Ic.IconPulse} />`}>测试连接<//>
              <${Button} theme="solid" onClick=${save} loading=${busy}>保存<//>
            <//>
          </div>
          ${test && !test.loading && html`<${Banner} style=${{ marginTop: 14 }} type=${test.ok ? 'success' : 'danger'} closeIcon=${null}
            description=${test.ok ? `连通了：${test.model}（${test.thinking ? '深度思考开' : '深度思考关'}，非流式${test.web_search ? '，联网搜索' : ''}），用时 ${test.elapsed} 秒；返回：${test.text}${test.request_id ? `；request_id ${test.request_id}` : ''}${test.note ? `；${test.note}` : ''}`
              : `没连通：${test.error}${test.request_id ? `（request_id ${test.request_id}）` : ''}${test.raw ? `；原始返回：${test.raw}` : ''}`} />`}
        <//>
        <${AILog} />
        </div>
        <div className="page" style=${{ gap: 14 }}>
          <${BrowserCard} st=${st} set=${set} />
          <${Card} title="核对" bodyClass="scroll" className="fill">
            <div className="form" style=${{ gridTemplateColumns: '96px minmax(0, 1fr)' }}>
              <${Field} label="核对人"><${Input} value=${st.reviewer} onChange=${set('reviewer')} placeholder="写入审核记录的 reviewer" style=${{ width: 220 }} /><//>
              <${Field} label="自动搜索">${sw('auto_search')}<span className="lbl">打开景区时自动搜景区名；</span>${sw('search_more')}<span className="lbl">没通过再搜别名</span>
                ${sw('search_core_spots')}<span className="lbl">再搜核心景点，最多</span><${InputNumber} hideButtons value=${st.max_extra} onChange=${set('max_extra')} min=${0} max=${20} style=${{ width: 80 }} suffix="个" /><//>
              <${Field} label="自动保留">${sw('auto_keep_similar')}<span className="lbl">地址相近、名称一致 / 子景点且同省市区的自动保留</span><//>
              <${Field} label="自动通过">${sw('auto_approve')}<span className="lbl">倒计时</span><${InputNumber} hideButtons value=${st.auto_approve_delay_ms} onChange=${set('auto_approve_delay_ms')} min=${0} step=${500} style=${{ width: 110 }} suffix="毫秒" /><//>
              <${Field} label="无人接管">${sw('idle_skip')}<${InputNumber} hideButtons value=${st.idle_skip_sec} onChange=${set('idle_skip_sec')} min=${3} style=${{ width: 90 }} suffix="秒" /><span className="lbl">没人操作就跳过、进入下一个</span><//>
              <${Field} label="搜索间隔"><${InputNumber} hideButtons value=${st.throttle_ms} onChange=${set('throttle_ms')} min=${500} step=${100} style=${{ width: 120 }} suffix="毫秒" /><span className="lbl">两次携程搜索的最小间隔</span><//>
              <${Field} label="补全地址">${sw('auto_address')}<span className="lbl">搜索后自动打开详情页补地址（较慢）</span><//>
            </div>
          <//>
          <${Card} title="图片采集" bodyClass="scroll">
            <div className="form" style=${{ gridTemplateColumns: '96px minmax(0, 1fr)' }}>
              <${Field} label="边核对边采集">${sw('auto_collect')}<span className="lbl">审核通过后自动采集图片</span><//>
              <${Field} label="每个 POI"><span className="lbl">最多</span><${InputNumber} hideButtons value=${st.collect_max_pages} onChange=${set('collect_max_pages')} min=${1} style=${{ width: 90 }} suffix="页" />
                <${InputNumber} hideButtons value=${st.collect_max_images} onChange=${set('collect_max_images')} min=${0} style=${{ width: 100 }} suffix="张" />
                <span className="lbl">连续</span><${InputNumber} hideButtons value=${st.collect_empty_pages} onChange=${set('collect_empty_pages')} min=${0} style=${{ width: 90 }} suffix="页" /><span className="lbl">无新图换下一个</span><//>
              <${Field} label="被限流时"><span className="lbl">连续</span><${InputNumber} hideButtons value=${st.collect_limit_streak} onChange=${set('collect_limit_streak')} min=${1} style=${{ width: 80 }} suffix="个" />
                <span className="lbl">POI 疑似限流就暂停</span><${InputNumber} hideButtons value=${st.collect_cooldown_min} onChange=${set('collect_cooldown_min')} min=${1} style=${{ width: 100 }} suffix="分钟" /><span className="lbl">，到时间自动继续</span><//>
              <${Field} label="每日上限"><span className="lbl">每天最多采</span><${InputNumber} hideButtons value=${st.collect_daily_poi_cap} onChange=${set('collect_daily_poi_cap')} min=${0} style=${{ width: 110 }} suffix="个 POI" /><span className="lbl">0 = 不限；到了暂停到第二天</span><//>
            </div>
            <div style=${{ marginTop: 14, textAlign: 'right' }}><${Button} theme="solid" onClick=${save} loading=${busy}>保存<//></div>
          <//>
        </div>
      </div>
    </div>`;
  }

  // ------------------------------------------------------------ 数据查看：MySQL 里已生成的训练数据（筛选、看完整内容、导出）
  const TD_DS = [['cs', '智能客服对话'], ['eval', '讲解内容评价'], ['narr', '个性化讲解']];
  const TD_KEYS = {
    cs: ['method', 'city', 'scenic', 'review', 'gen_date', 'date_from', 'date_to', 'sid'],
    eval: ['city', 'scenic', 'review', 'verdict', 'gen_date', 'sid'],
    narr: ['city', 'scenic', 'review', 'gen_date', 'sid'],
  };
  const TD_FMT = {
    cs: [['l1_jsonl', '标注交付 L1 JSONL（给标注员，不含结束方式 / 满意度 / source）'], ['prov_jsonl', '溯源 sidecar JSONL（结束方式 + 满意度 + source）'],
      ['jsonl', '完整 JSONL（L1 + source）'], ['json', '完整 JSON 数组'], ['csv_sessions', '会话表 CSV（Excel 直接打开）'], ['csv_turns', '轮次表 CSV（一行一条消息）'],
      ...Object.entries(COT_FMT)],
    gd: [['l1_jsonl', '标注交付 L1 JSONL（给标注员，不含标准答案）'], ['prov_jsonl', '溯源 sidecar JSONL（标准答案 + source）'],
      ['jsonl', '完整 JSONL（L1 + 答案 + source）'], ['json', '完整 JSON 数组'], ['csv', '表 CSV（含 record_json，Excel 直接打开）'],
      ...Object.entries(COT_FMT)],
  };
  const TD_METHOD = { llm_rewrite: '改写真实对话', llm_expand: '按景区数据扩展', llm_eval: '讲解内容评价', llm_narr: '个性化讲解' };
  const parseYmd = (v) => (v && /^\d{8}$/.test(v) ? new Date(+v.slice(0, 4), +v.slice(4, 6) - 1, +v.slice(6)) : null);
  function tdExportUrl(ds, f, fmtKey) {
    const pick = Object.fromEntries(TD_KEYS[ds].map((k) => [k, f[k] || '']));
    return ds === 'cs' ? `/api/cs/export?${qs({ fmt: fmtKey, ...pick })}` : `/api/gd/export?${qs({ task: ds, fmt: fmtKey, ...pick })}`;
  }
  const tdReview = (r) => html`<${Tag} size="small" color=${r.needs_review ? 'amber' : 'green'}>${r.needs_review ? '需复核' : '通过'}<//>`;
  const tdTime = (v) => html`<span className="num sm nw muted" title=${v || ''}>${(v || '').slice(5, 16) || '—'}</span>`;

  function TdExportMenu({ ds, f, label, disabled, theme }) {
    const items = TD_FMT[ds === 'cs' ? 'cs' : 'gd'];
    return html`<${Dropdown} trigger="click" position="bottomRight" disabled=${disabled} render=${html`<${Dropdown.Menu}>
        ${items.map(([k, t]) => html`<${Dropdown.Item} key=${k} onClick=${() => { window.location.href = tdExportUrl(ds, f, k); }}>${t}<//>`)}<//>`}>
      <${Button} theme=${theme || 'light'} disabled=${disabled} icon=${html`<${Ic.IconDownload} />`}>${label}<//>
    <//>`;
  }

  /** 一条样本：溯源信息 + 内容（和处理记录的「④ 生成结果」一样），可上一条 / 下一条、复制 / 下载 JSON */
  function TdItemSheet({ ds, row, pos, onClose, onPrev, onNext }) {
    const [rec, setRec] = useState(null);
    const [err, setErr] = useState(null);
    useEffect(() => {
      setRec(null); setErr(null);
      if (row) api(`/api/td/item?${qs({ ds, id: row.id, travel_date: row.travel_date })}`).then(setRec).catch((e) => setErr(e.message));
    }, [ds, row && row.id, row && row.travel_date]);
    useEffect(() => {
      if (!row) return undefined;
      const f = (e) => {
        if (/^(INPUT|TEXTAREA|SELECT)$/.test((e.target && e.target.tagName) || '')) return;
        if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') { e.preventDefault(); onPrev(); }
        if (e.key === 'ArrowDown' || e.key === 'ArrowRight') { e.preventDefault(); onNext(); }
      };
      window.addEventListener('keydown', f);
      return () => window.removeEventListener('keydown', f);
    });
    const text = rec ? JSON.stringify(rec, null, 2) : '';
    const copy = async () => { try { await navigator.clipboard.writeText(text); Toast.success('已复制'); } catch (e) { Toast.error('浏览器不让复制，用「下载 JSON」'); } };
    const download = () => {
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([text + '\n'], { type: 'application/json' }));
      a.download = `${row.id}.json`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    };
    const g = (rec && rec.source) || {};
    const kn = g.knowledge || {};
    const basis = g.dialogue_id ? html`原始对话 <b>${g.dialogue_id}</b> · ${g.attraction_name || ''} · ${g.intent_type || ''}${g.source_url ? html` · <a href=${g.source_url} target="_blank" rel="noreferrer">原文</a>` : ''}`
      : g.generate_method === 'llm_expand' ? html`${g.topic_name || g.topic || ''}${kn.spot ? ` · 讲解资料「${kn.spot}」（${kn.kind || ''} ${kn.unit_id || ''}）` : ''} · 景区表字段 ${(g.fact_fields || []).length} 个
          ${(g.style_refs || []).length ? html`<div className="muted">参考问法：${g.style_refs.map((x) => x.dialogue_id + (x.dataset ? `（${x.dataset}）` : '')).join('、')}</div>` : ''}`
        : g.kb_name ? html`${g.kb_name} · 知识单元 ${g.unit_id || '—'}${(g.fact_sources || []).length ? html`<div className="muted">出处：${g.fact_sources.map((x, i) => html`<span key=${i}>${i ? '；' : ''}${x.url
          ? html`<a href=${x.url} target="_blank" rel="noreferrer">${x.publisher || x.title || x.url}</a>` : `${x.publisher || ''} ${x.title || ''}`}</span>`)}</div>` : ''}` : '—';
    return html`<${SideSheet} visible=${!!row} onCancel=${onClose} closeOnEsc width=${780}
      title=${row ? html`<span>${row.scenic_name || '—'} <span className="muted sm num" style=${{ fontWeight: 400, marginLeft: 6 }}>${row.id}</span></span>` : ''}
      footer=${row && html`<div className="td-foot">
        <${Button} icon=${html`<${Ic.IconChevronUp} />`} onClick=${onPrev} disabled=${!pos || pos.i <= 0}>上一条<//>
        <${Button} icon=${html`<${Ic.IconChevronDown} />`} onClick=${onNext} disabled=${!pos || (pos.i >= pos.n - 1 && !pos.more)}>下一条<//>
        <span className="muted sm">${pos ? `第 ${fmt(pos.i + 1)} / ${fmt(pos.total)} 条 · ↑↓ 翻页` : ''}</span>
        <span className="grow"></span>
        <${Button} icon=${html`<${Ic.IconCopy} />`} onClick=${copy} disabled=${!rec}>复制 JSON<//>
        <${Button} theme="solid" icon=${html`<${Ic.IconDownload} />`} onClick=${download} disabled=${!rec}>下载这条 JSON<//>
      </div>`}>
      ${err ? html`<${Banner} type="danger" closeIcon=${null} description=${err} />` : !rec ? html`<div style=${{ padding: 40, textAlign: 'center' }}><${Spin} /></div>` : html`<div>
        <div className="kv sm td-src">
          <span>生成方式</span><div>${TD_METHOD[g.generate_method] || g.generate_method || '—'}${g.variant ? ` · 第 ${g.variant} 版` : ''}</div>
          <span>依据</span><div>${basis}</div>
          <span>意图分类</span><div>${csIntent(g.intent_class)}</div>
          <span>模型</span><div>${g.model || '—'}${g.prompt_version ? html` <span className="muted">· 提示词 ${g.prompt_version}</span>` : ''}</div>
          <span>生成时间</span><div>${g.generated_at || '—'}</div>
        </div>
        ${g.facts && Object.keys(g.facts).length ? html`<details className="td-facts"><summary className="muted sm">用到的景区资料（${Object.keys(g.facts).length} 项）</summary>
          <div className="kv sm">${Object.entries(g.facts).map(([k, v]) => html`<span key=${'k' + k}>${k}</span><div key=${'v' + k}>${String(v)}</div>`)}</div></details>` : ''}
        <${RecordView} rec=${rec} />
      </div>`}
    <//>`;
  }

  function TdPage({ query, cities }) {
    const ds = TD_DS.some(([k]) => k === query.ds) ? query.ds : 'cs';
    const f = Object.fromEntries(TD_KEYS[ds].map((k) => [k, query[k] || '']));
    const fkey = qs({ ds, ...f });
    // 筛选条件放在地址栏里：刷新、收藏、发链接给别人都还是这批数据
    const setQ = (patch) => go('td', { ds, ...f, ...patch });
    const setK = (k) => (v) => setQ({ [k]: v || '' });
    const [kw, setKw] = useState(f.scenic);
    const [sidKw, setSidKw] = useState(f.sid);
    const [sel, setSel] = useState([]);
    const [cur, setCur] = useState(-1);
    useEffect(() => { setKw(query.scenic || ''); setSidKw(query.sid || ''); setSel([]); setCur(-1); }, [fkey]); // eslint-disable-line
    const [sum, refreshSum] = usePoll(() => api('/api/td/summary'), 0);
    const list = useInfinite('/api/td/list', { ds, ...f }, 50);
    const row = cur >= 0 ? list.items[cur] : null;
    const filtered = TD_KEYS[ds].some((k) => f[k]);
    const scenicCol = (sub) => ({ title: '景区', dataIndex: 'scenic_name', width: 200, render: (v, r) => html`<div className="cell-2"><div className="t ell">${v || '—'}</div>
      <div className="d ell">${sub(r)}</div></div>` });
    const preview = (title) => ({ title, dataIndex: 'preview', render: (v, r) => html`<div className="cell-2"><div className="ell sm" title=${v}>${v || '—'}</div>
      ${r.needs_review && r.flags.length ? html`<div className="d ell" style=${{ color: '#9a5b00' }} title=${r.flags.join('；')}>${r.flags.join('；')}</div>` : ''}</div>` });
    const cols = {
      cs: [
        { title: '质检', dataIndex: 'needs_review', width: 74, render: (v, r) => tdReview(r) },
        scenicCol((r) => [shortCity(r.city), r.scenic_id].filter(Boolean).join(' · ')),
        { title: '方式 / 主题', dataIndex: 'topic', width: 150, render: (v, r) => html`<div className="cell-2"><div className="ell">${r.method_name} · ${v || '—'}</div>
          <div className="d">${r.variant ? `第 ${r.variant} 版 · ` : ''}${r.channel || ''}</div></div>` },
        { title: '意图分类', dataIndex: 'intent_l1', width: 150, render: (v, r) => html`<div className="cell-2"><div className="ell">${v || '—'}${r.intent_l2 ? ` / ${r.intent_l2}` : ''}</div>
          ${r.intent_items ? html`<div className="d ell" title=${r.intent_items}>${r.intent_items}</div>` : ''}</div>` },
        preview('游客首句'),
        { title: '消息', dataIndex: 'turns', width: 58, align: 'right', render: (v) => html`<span className="num">${v}</span>` },
        { title: '结束 / 满意度', dataIndex: 'end_type', width: 132, render: (v, r) => html`<div className="cell-2"><div className="ell sm">${v || '—'}</div><div className="d">${r.satisfaction != null ? `${r.satisfaction} 分` : '未评'}</div></div>` },
        { title: '会话时间', dataIndex: 'start_time', width: 104, render: tdTime },
        { title: '生成时间', dataIndex: 'generated_at', width: 104, render: tdTime },
      ],
      eval: [
        { title: '质检', dataIndex: 'needs_review', width: 74, render: (v, r) => tdReview(r) },
        scenicCol((r) => r.spot && r.spot !== r.scenic_name ? r.spot : [shortCity(r.city), r.scenic_id].filter(Boolean).join(' · ')),
        { title: '结论 / 总分', dataIndex: 'verdict', width: 116, render: (v, r) => html`<span className="nw"><${Tag} size="small" color=${{ 合格: 'green', 需改进: 'amber', 不合格: 'red' }[v] || 'grey'}>${v || '—'}<//>
          ${r.score != null ? html` <b className="num">${r.score}</b>` : ''}</span>` },
        { title: '放进的问题', dataIndex: 'issues', width: 86, align: 'right', render: (v) => html`<span className="num">${v ?? '—'}</span>` },
        preview('讲解文字'),
        { title: '知识来源', dataIndex: 'kb_kind', width: 120, render: (v) => html`<span className="ell sm">${v || '—'}</span>` },
        { title: '生成时间', dataIndex: 'generated_at', width: 104, render: tdTime },
      ],
      narr: [
        { title: '质检', dataIndex: 'needs_review', width: 74, render: (v, r) => tdReview(r) },
        scenicCol((r) => r.spot || [shortCity(r.city), r.scenic_id].filter(Boolean).join(' · ')),
        { title: '游客客群', dataIndex: 'visitor_group', width: 96, render: (v) => v || '—' },
        { title: '字数', dataIndex: 'char_count', width: 86, align: 'right', render: (v, r) => html`<span className="num nw">${v ?? '—'}<span className="muted"> / ${r.char_limit ?? '—'}</span></span>` },
        preview('参考讲解词'),
        { title: '知识来源', dataIndex: 'kb_kind', width: 120, render: (v) => html`<span className="ell sm">${v || '—'}</span>` },
        { title: '生成时间', dataIndex: 'generated_at', width: 104, render: tdTime },
      ],
    }[ds];
    const s = sum && sum[ds];
    const tabLabel = (k, n) => {
      const x = sum && sum[k];
      return html`<span>${n}${x ? (x.total == null ? html` <${Tooltip} content=${x.error}><span style=${{ color: '#c62828' }}>!</span><//>` : html` <b className="num">${fmt(x.total)}</b>`) : ''}</span>`;
    };
    const go2 = (i) => {
      if (i < 0) return;
      if (i < list.items.length) setCur(i);
      else if (list.hasMore) { list.loadMore(); Toast.info('正在加载下一页，稍后再按一次'); }
    };
    return html`<div className="page">
      <${Card} title="已生成的训练数据" style=${{ flex: 'none' }}
        help="直接查 MySQL 里已经生成的样本：服务重启、刷新页面都还在。「训练数据」页的「处理记录」只是当前任务最近 1000 条（内存里），这里是全部。筛选条件和导出完全一致，看到的就是导出的那一批；筛选条件保存在地址栏，刷新不丢。"
        sub=${s && s.total != null ? `MySQL 里共 ${fmt(s.total)} 条${s.review ? `，需复核 ${fmt(s.review)}` : ''}${ds === 'cs' && s.rewrite != null ? `（改写 ${fmt(s.rewrite)} · 扩展 ${fmt(s.expand)}）` : ''}` : ''}
        extra=${html`<span className="toolbar">
          <${Button} icon=${html`<${Ic.IconRefresh} />`} onClick=${() => { list.reload(); refreshSum(); }}>刷新<//>
          <${TdExportMenu} ds=${ds} f=${f} theme="solid" label=${`导出${filtered ? '筛选结果' : '全部'}${list.total != null ? ` ${fmt(list.total)} 条` : ''}`} disabled=${!list.total} />
        </span>`}>
        <div className="td-bar">
          <${RadioGroup} type="button" value=${ds} onChange=${(e) => go('td', { ds: e.target.value })}>
            ${TD_DS.map(([k, n]) => html`<${Radio} key=${k} value=${k}>${tabLabel(k, n)}<//>`)}
          <//>
          ${ds === 'cs' && html`<${Select} value=${f.method} onChange=${setK('method')} style=${{ width: 140 }}
            optionList=${[{ value: '', label: '全部生成方式' }, { value: 'llm_rewrite', label: '改写真实对话' }, { value: 'llm_expand', label: '按景区数据扩展' }]} />`}
          <${CitySelect} value=${f.city} onChange=${setK('city')} cities=${cities} style=${{ width: 120 }} />
          <${Input} value=${kw} onChange=${setKw} onEnterPress=${() => setK('scenic')(kw.trim())} onClear=${() => setK('scenic')('')} showClear
            placeholder="景区ID 或名称，逗号分隔，回车" prefix=${html`<${Ic.IconSearch} />`} style=${{ width: 220 }} />
          <${Select} value=${f.review} onChange=${setK('review')} style=${{ width: 110 }}
            optionList=${[{ value: '', label: '全部质检' }, { value: 'ok', label: '质检通过' }, { value: 'review', label: '需复核' }]} />
          ${ds === 'eval' && html`<${Select} value=${f.verdict} onChange=${setK('verdict')} style=${{ width: 110 }}
            optionList=${[{ value: '', label: '全部结论' }, ...['合格', '需改进', '不合格', '拒答'].map((x) => ({ value: x, label: x }))]} />`}
          <${DatePicker} value=${parseYmd(f.gen_date)} onChange=${(d) => setK('gen_date')(d ? ymd(d) : '')} placeholder="生成日期" style=${{ width: 140 }} density="compact" />
          ${ds === 'cs' && html`<${DatePicker} type="dateRange" value=${f.date_from && f.date_to ? [parseYmd(f.date_from), parseYmd(f.date_to)] : null}
            onChange=${(v) => setQ({ date_from: v && v[0] ? ymd(v[0]) : '', date_to: v && v[1] ? ymd(v[1]) : '' })}
            placeholder=${['会话开始', '会话结束']} style=${{ width: 230 }} density="compact" />`}
          <${Input} value=${sidKw} onChange=${setSidKw} onEnterPress=${() => setK('sid')(sidKw.trim())} onClear=${() => setK('sid')('')} showClear
            placeholder=${ds === 'cs' ? 'session_id，回车' : ds === 'eval' ? 'eval_task_id，回车' : 'request_id，回车'} style=${{ width: 190 }} />
          ${filtered && html`<a className="sm" onClick=${() => go('td', { ds })}>清空筛选</a>`}
        </div>
      <//>
      <${Card} title=${TD_DS.find((x) => x[0] === ds)[1]} className="fill" bodyClass="flush"
        sub=${list.total != null ? `${filtered ? '符合条件' : '共'} ${fmt(list.total)} 条${ds === 'cs' && list.turns ? ` · ${fmt(list.turns)} 条消息` : ''} · 新生成的在前 · 点一行看完整内容` : ''}
        extra=${sel.length ? html`<span className="toolbar"><span className="muted sm">已选 ${sel.length} 条</span>
          <${TdExportMenu} ds=${ds} f=${{ sid: sel.join(',') }} label="导出选中" />
          <${Button} theme="borderless" onClick=${() => setSel([])}>取消选择<//></span>` : null}>
        <${InfiniteTable} list=${list} columns=${cols} rowKey="id" unit="条"
          onRowClick=${(r) => setCur(list.items.indexOf(r))} rowClassName=${(r) => (row && r.id === row.id ? 'td-cur' : '')}
          rowSelection=${{ selectedRowKeys: sel, onChange: (keys) => setSel(keys) }}
          emptyText=${filtered ? '没有符合条件的数据，换个筛选条件试试' : 'MySQL 里还没有这类数据：到「训练数据」页生成（工作台生成的数据只写 MySQL）'} />
      <//>
      <${TdItemSheet} ds=${ds} row=${row} onClose=${() => setCur(-1)}
        pos=${row ? { i: cur, n: list.items.length, total: list.total, more: list.hasMore } : null}
        onPrev=${() => go2(cur - 1)} onNext=${() => go2(cur + 1)} />
    </div>`;
  }

  /** 断点水印：这个数据集已完成多少个生成单元；停掉再开始会跳过它们接着跑 */
  const WM_DS = { rewrite: 'cs_rewrite', expand: 'cs_expand', guide_eval: 'guide_eval', guide_narr: 'guide_narr', img: 'img_label' };
  function WatermarkLine({ ds, tick }) {
    const [wm] = usePoll(() => api('/api/watermark'), 10000, [tick]);
    const x = wm && wm[ds];
    if (!x) return null;
    return html`<div className="wm-line"><${Tooltip} content="每条样本写进 MySQL 后，在水印表 gen_watermark 记下它的生成单元（同一份资料的第几版），样本的 source.watermark 也带着同一个标记。停掉再开始、换电脑、换目录都以水印表为准跳过已完成的，不会重复调用模型；清理数据会同步清水印。">
      <span><${Ic.IconBookmark} /> 断点水印：已完成 <b className="num">${fmt(x.done)}</b> 个生成单元${x.skipped ? html`，跳过 <b className="num">${fmt(x.skipped)}</b>` : ''}${x.review ? html`（需复核 ${fmt(x.review)}）` : ''}
      ${x.last_run ? html`<span className="muted"> · 最近一次任务 ${x.last_run}</span>` : ''} · 再开始会接着跑</span><//></div>`;
  }

  // ------------------------------------------------------------ AI 标注
  // 按《文旅标注核心任务与 AI 模型标注用例》让模型代替标注员打标签，输出带推理链的训练数据；结果在 MySQL 的四张表里，这里拼起来看
  const LB_TASKS = [['img', 'IMG 景点图像识别', true], ['cs', 'CS 智能客服', false], ['ge', 'GE 讲解内容评价', false], ['sen', 'SEN 评价情感', false], ['nar', 'NAR 个性化讲解', false]];
  const LB_RESULT = { match: ['选中', 'green'], unsure: ['无法判断', 'amber'], mismatch: ['错配', 'orange'], invalid: ['无效', 'grey'] };
  const LB_DEC = { 选中: 'green', 排除: 'red', 无法区分: 'amber', 不符: 'grey' };
  const LB_KEYS = ['city', 'scenic', 'result', 'consistent', 'review', 'gen_date', 'sid'];
  const LB_DEF = { file: '', city: '', scenic: '', per_poi: 5, variants: 1, limit: 20, workers: 3, retry: 1, seed: 7, ai_model: '' };
  const lbExportUrl = (f, fmt) => `/api/label/export?${qs({ ...f, fmt })}`;
  const lbResultTag = (r) => { const [t, c] = LB_RESULT[r.label_result_type || r.result_type] || ['—', 'grey']; return html`<${Tag} size="small" color=${c}>${t}<//>`; };
  const lbConsist = (v) => (v == null ? html`<span className="muted sm">—</span>` : v ? html`<span className="lb-ok sm">与来源一致</span>` : html`<span className="lb-bad sm">与来源不一致</span>`);

  function LbExportMenu({ f, label, theme, formats, disabled }) {
    return html`<${Dropdown} trigger="click" position="bottomRight" disabled=${disabled} render=${html`<${Dropdown.Menu}>
        <${Dropdown.Title}>完整结构 = 四张表按 label_task_id 拼好<//>
        ${Object.entries(formats || {}).map(([k, t]) => html`<${Dropdown.Item} key=${k} onClick=${() => { window.location.href = lbExportUrl(f, k); }}>${t}${k.startsWith('sft_') ? html` <span className="muted sm">只出质检通过的</span>` : ''}<//>`)}<//>`}>
      <${Button} theme=${theme || 'light'} disabled=${disabled} icon=${html`<${Ic.IconDownload} />`}>${label}<//>
    <//>`;
  }

  /** 一条标注：图片 | 3 个候选（选中 / 排除 + 理由）| 图特征 | 推理链；下面是完整结构 / 微调样本 / 四张表 / 模型原始输出 */
  function LbView({ d }) {
    const rec = d.record, lb = rec.label, q = rec.quality;
    const [big, setBig] = useState(false);
    const [hl, setHl] = useState(null);  // 鼠标停在哪条图特征上：高亮它的 bbox
    const boxes = rec.features.filter((f) => f.bbox);
    return html`<div className="lb-view">
      <div className="lb-top">
        <div className="lb-img">
          <div className="lb-imgbox">
            <img src=${rec.image.image_url} referrerpolicy="no-referrer" onClick=${() => setBig(true)} alt="" />
            ${boxes.map((f) => html`<div key=${f.seq} className=${'lb-box' + (hl === f.seq ? ' on' : '')}
              style=${{ left: f.bbox[0] / 10 + '%', top: f.bbox[1] / 10 + '%', width: (f.bbox[2] - f.bbox[0]) / 10 + '%', height: (f.bbox[3] - f.bbox[1]) / 10 + '%' }}><span>${f.seq}</span></div>`)}
          </div>
          <div className="muted sm" style=${{ marginTop: 6, lineHeight: 1.6 }}>来源：<b style=${{ color: 'var(--ink)' }}>${rec.image.scenic_name}</b>${rec.image.poi_name && rec.image.poi_name !== rec.image.scenic_name ? ` · POI ${rec.image.poi_name}` : ''}
            <br />${[rec.image.province, rec.image.city, rec.image.district].filter(Boolean).join(' ')} · ${rec.image.image_width || '?'}×${rec.image.image_height || '?'}
            <br /><span className="num">${rec.image.record_id}</span> · <a href=${rec.image.image_url} target="_blank" rel="noreferrer">原图</a></div>
        </div>
        <div className="lb-right">
          <div className="lb-res">
            <span className="muted sm">标注结果</span> ${lbResultTag(lb)} <b style=${{ fontSize: 16 }}>${lb.result}</b>
            ${lb.result_type === 'match' ? lbConsist(lb.is_consistent) : ''}
            ${lb.confidence != null ? html`<span className="muted sm">置信度 ${lb.confidence}</span>` : ''}
            ${lb.boundary && lb.boundary !== '无' ? html`<${Tag} size="small">${lb.boundary}<//>` : ''}
            <span className="grow"></span>
            <${Tag} size="small" color=${q.needs_review ? 'amber' : 'green'}>${q.needs_review ? '需复核' : '质检通过'}<//>
          </div>
          ${q.check_flags.length ? html`<div className="lb-flags">${q.check_flags.map((x, i) => html`<div key=${i}>· ${x}</div>`)}</div>` : ''}
          <h4>① 三个候选 <span className="muted sm">来源 / 干扰项不给模型看，模型盲选</span></h4>
          <div className="lb-cands">${rec.candidates.map((c) => html`<div key=${c.no} className=${'lb-cand' + (c.decision === '选中' ? ' on' : '')}>
            <div className="h"><b className="no">${c.no}</b><b className="ell">${c.scenic_name}</b>
              <${Tag} size="small" color=${LB_DEC[c.decision] || 'grey'}>${c.decision || '—'}<//></div>
            <div className="m sm">${[c.city, [c.main_type, c.sub_type].filter(Boolean).join('·'), c.grade].filter(Boolean).join(' · ')}</div>
            <div className="m sm"><${Tag} size="small" color=${c.role === '来源' ? 'violet' : 'white'}>${c.role}<//> <span className="muted">${c.role === '来源' ? '' : c.pick_rule}</span></div>
            <div className="r">${c.reason || '—'}</div>
          </div>`)}</div>
          <h4>② 图特征（感知层） <span className="muted sm">${rec.features.length} 条 · ${boxes.length} 条带 bbox，鼠标停留在左图高亮</span></h4>
          ${rec.features.length ? html`<div className="lb-feats">${rec.features.map((f) => html`<div key=${f.seq} onMouseEnter=${() => setHl(f.seq)} onMouseLeave=${() => setHl(null)}>
            <b className="num muted">${f.seq}</b><${Tag} size="small" color="blue">${f.type}<//><span>${f.desc}</span>
            ${f.bbox ? html`<span className="muted sm num">[${f.bbox.join(',')}]</span>` : f.type === '环境光线' ? html`<span className="muted sm">整图</span>` : html`<span className="lb-warn sm">未定位</span>`}</div>`)}</div>` : html`<div className="muted sm">—</div>`}
        </div>
      </div>
      <h4>③ 推理链 <span className="muted sm">主体形态 → 材质结构 → 环境光线 → 逐一排除 → 结论</span></h4>
      ${rec.reasoning.steps.length ? html`<ol className="lb-steps">${rec.reasoning.steps.map((s) => html`<li key=${s.no}><b>${s.step}</b><span>${s.text}</span></li>`)}</ol>` : ''}
      <div className="lb-text"><span className="muted sm">推理描述（${rec.reasoning.char_count || 0} 字）</span><div>${rec.reasoning.text || '—'}</div></div>
      <${Tabs} type="line" size="small" defaultActiveKey="json" style=${{ marginTop: 8 }}>
        <${TabPane} tab="完整结构" itemKey="json"><pre className="log lb-pre">${JSON.stringify(rec, null, 2)}</pre><//>
        <${TabPane} tab="微调样本" itemKey="sft">${d.sft ? html`<pre className="log lb-pre">${JSON.stringify(d.sft, null, 2)}</pre>`
          : html`<div className="muted" style=${{ padding: 12 }}>预检判无效、没调模型的不出微调样本</div>`}<//>
        <${TabPane} tab="四张表" itemKey="tables"><div className="lb-tables">${Object.entries(d.tables).map(([t, rows]) => html`<div key=${t}>
          <div className="t"><b className="num">${t}</b> <span className="muted sm">${rows.length} 行</span></div>
          <div className="lb-tw"><table><thead><tr>${Object.keys(rows[0] || {}).map((k) => html`<th key=${k}>${k}</th>`)}</tr></thead>
            <tbody>${rows.map((r, i) => html`<tr key=${i}>${Object.values(r).map((v, j) => html`<td key=${j} title=${v == null ? '' : String(v)}>${v == null ? '' : String(v)}</td>`)}</tr>`)}</tbody></table></div>
        </div>`)}</div><//>
        <${TabPane} tab="模型原始输出" itemKey="raw"><pre className="log lb-pre">${d.model_raw || '—'}</pre><//>
      <//>
      ${big && html`<${ImagePreview} src=${rec.image.image_url} visible=${big} onVisibleChange=${setBig} />`}
    </div>`;
  }

  function LbItemSheet({ row, pos, onClose, onPrev, onNext }) {
    const [d, setD] = useState(null);
    const [err, setErr] = useState(null);
    useEffect(() => { setD(null); setErr(null); if (row) api(`/api/label/item?${qs({ id: row.id })}`).then(setD).catch((e) => setErr(e.message)); }, [row && row.id]);
    useEffect(() => {
      if (!row) return undefined;
      const f = (e) => {
        if (/^(INPUT|TEXTAREA|SELECT)$/.test((e.target && e.target.tagName) || '')) return;
        if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') { e.preventDefault(); onPrev(); }
        if (e.key === 'ArrowDown' || e.key === 'ArrowRight') { e.preventDefault(); onNext(); }
      };
      window.addEventListener('keydown', f);
      return () => window.removeEventListener('keydown', f);
    });
    const copy = async (o) => { try { await navigator.clipboard.writeText(JSON.stringify(o, null, 2)); Toast.success('已复制'); } catch (e) { Toast.error('浏览器不让复制'); } };
    return html`<${SideSheet} visible=${!!row} onCancel=${onClose} closeOnEsc width=${1040}
      title=${row ? html`<span>${row.scenic_name || '—'} <span className="muted sm num" style=${{ fontWeight: 400, marginLeft: 6 }}>${row.id}</span></span>` : ''}
      footer=${row && html`<div className="td-foot">
        <${Button} icon=${html`<${Ic.IconChevronUp} />`} onClick=${onPrev} disabled=${!pos || pos.i <= 0}>上一条<//>
        <${Button} icon=${html`<${Ic.IconChevronDown} />`} onClick=${onNext} disabled=${!pos || (pos.i >= pos.n - 1 && !pos.more)}>下一条<//>
        <span className="muted sm">${pos ? `第 ${fmt(pos.i + 1)} / ${fmt(pos.total)} 条 · ↑↓ 翻页` : ''}</span>
        <span className="grow"></span>
        <${Button} icon=${html`<${Ic.IconCopy} />`} onClick=${() => copy(d.record)} disabled=${!d}>复制完整结构<//>
        <${Button} theme="solid" icon=${html`<${Ic.IconCopy} />`} onClick=${() => copy(d.sft)} disabled=${!d || !d.sft}>复制微调样本<//>
      </div>`}>
      ${err ? html`<${Banner} type="danger" closeIcon=${null} description=${err} />` : !d ? html`<div style=${{ padding: 40, textAlign: 'center' }}><${Spin} /></div>` : html`<${LbView} d=${d} />`}
    <//>`;
  }

  /** 处理记录里的一条：候选 → 每次发给模型的提示词 / 原始返回（质检没过会带着问题重写）→ 结果 */
  function LbRunSheet({ jobId, n, onClose }) {
    const [d, setD] = useState(null);
    useEffect(() => { setD(null); if (n) api(`/api/label/run_item/${jobId}/${n}`).then(setD).catch((e) => setD({ error: e.message })); }, [jobId, n]);
    const ex = (d && d.exchange) || {};
    return html`<${SideSheet} visible=${!!n} onCancel=${onClose} closeOnEsc width=${1100} title=${d && d.img ? `数据交换 · ${d.img.scenic_name} · ${d.img.image_id}` : '数据交换'}>
      ${!d ? html`<${Spin} />` : html`<div className="xchg">
        <div className="col">
          <h4>① 图片与候选</h4>
          ${d.img && html`<img className="lb-thumb-l" src=${d.img.image_url} referrerpolicy="no-referrer" alt="" />`}
          ${(ex.candidates || []).map((c) => html`<div key=${c.no} className="sm" style=${{ marginTop: 4 }}><b>${c.no}.</b> ${c.scenic_name} <span className="muted">${c.role}${c.role === '来源' ? '' : ' · ' + c.pick_rule}</span></div>`)}
        </div>
        <div className="col">
          ${(ex.calls || []).length ? ex.calls.map((c, i) => html`<div key=${i}>
            <h4>② 第 ${i + 1} 次发给模型 ${i ? html`<span className="muted">（按质检问题重写）</span>` : ''}</h4>
            <pre className="log" style=${{ maxHeight: 240 }}>${c.prompt}</pre>
            <h4>③ 模型返回 <span className="muted">${c.elapsed != null ? `用时 ${c.elapsed} 秒` : ''}${c.request_id ? ` · request_id ${c.request_id}` : ''}</span></h4>
            <pre className="log" style=${{ maxHeight: 220 }}>${c.raw}</pre></div>`) : html`<div className="muted">${d.kind === 'invalid' ? '预检判无效，没有调用模型' : '没有调用记录'}</div>`}
        </div>
        <div className="col">
          <h4>④ 结果</h4>
          ${d.record ? html`<div className="kv sm"><span>标注结果</span><div>${lbResultTag(d.record.label)} ${d.record.label.result}</div>
            <span>与来源</span><div>${lbConsist(d.record.label.is_consistent)}</div>
            <span>质检</span><div>${d.record.quality.needs_review ? d.record.quality.check_flags.join('；') : '通过'}</div>
            <span>推理描述</span><div>${d.record.reasoning.text}</div></div>
            <div style=${{ marginTop: 10 }}><a onClick=${() => { onClose(); go('label', { sid: d.record.label_task_id }); }}>在标注结果里打开</a></div>`
            : html`<${Banner} type="danger" closeIcon=${null} description=${d.error || '没有结果'} />`}
        </div>
      </div>`}
    <//>`;
  }

  function LbRun({ meta, cities, onDone }) {
    const [p, setP] = useState(LB_DEF);
    useEffect(() => { if (meta && meta.params) setP((o) => ({ ...o, ...meta.params })); }, [meta && JSON.stringify(meta.params)]); // eslint-disable-line
    const set = (k) => (v) => setP((o) => ({ ...o, [k]: v }));
    const [pv, setPv] = useState(null);
    const [busy, setBusy] = useState(false);
    const [jobId, setJobId] = useState(0);
    const [cur, setCur] = useState(0);
    const [st, refresh] = usePoll(() => api(`/api/label/state${jobId ? `?job_id=${jobId}` : ''}`), 1500, [jobId]);
    const job = st && st.job, stats = (job && job.stats) || {};
    const running = job && ['queued', 'running'].includes(job.status);
    useEffect(() => { if (job && !running) onDone(); }, [job && job.id, job && job.status]); // eslint-disable-line
    const doPreview = async () => { setBusy(true); try { setPv(await post('/api/label/preview', p)); } catch (e) { Toast.error(e.message); } setBusy(false); };
    const start = async () => { try { const j = await post('/api/label/start', p); setJobId(j.id); Toast.success(`已开始 #${j.id}`); refresh(); } catch (e) { Toast.error(e.message); } };
    const stop = async () => { try { await post('/api/label/stop', { job_id: job && job.id }); Toast.info('正在停止…'); refresh(); } catch (e) { Toast.error(e.message); } };
    const elapsed = job && job.started ? Math.max(0, Math.round(((job.finished ? new Date(job.finished.replace(' ', 'T')) : new Date()) - new Date(job.started.replace(' ', 'T'))) / 1000)) : 0;
    const cols = [
      { title: '#', dataIndex: 'n', width: 50, render: (v) => html`<span className="num muted">${v}</span>` },
      { title: '图片', dataIndex: 'image_url', width: 74, render: (v) => html`<img className="lb-thumb" src=${v} referrerpolicy="no-referrer" loading="lazy" alt="" />` },
      { title: '来源景区', dataIndex: 'scenic_name', render: (v, r) => html`<div className="cell-2"><div className="t ell">${v || '—'}</div><div className="d ell">${r.poi_name || ''}</div></div>` },
      { title: '结果', dataIndex: 'result', width: 200, render: (v, r) => (r.kind === 'fail' ? html`<${Tag} size="small" color="red">失败<//>`
        : html`<div className="cell-2"><div className="ell">${lbResultTag(r)} ${r.result_type === 'match' ? v : ''}</div><div className="d">${lbConsist(r.consistent)}</div></div>`) },
      { title: '说明', dataIndex: 'flags', render: (v, r) => html`<div className="ell sm" style=${{ color: r.error ? '#c62828' : r.needs_review ? '#9a5b00' : undefined }} title=${r.error || v.join('；')}>${r.error || v.join('；') || (r.calls > 1 ? `重写 ${r.calls - 1} 次后通过` : '—')}</div>` },
      { title: '用时', dataIndex: 'elapsed', width: 60, align: 'right', render: (v) => html`<span className="num sm">${v != null ? v + 's' : ''}</span>` },
    ];
    const box = useRef(null); const h = useHeight(box);
    return html`<div className="page">
      <div className="row2 even" style=${{ flex: 'none' }}>
        <${Card} title="AI 标注 · 景点图像识别" help="每张图配 3 个候选：图片来源景区 + 2 个外观相近的干扰项（同子类型 / 子类型相近 / 同主类型 / 名称同类，优先 4A/5A、不同城市），顺序打乱。引导标注（v4）：提示词里告诉模型哪个是来源，看得出就选来源、另外两个排除；遮挡超过六成、同框同类主体面积相近标无法判断（写明信息不足），串图标错配，不硬给答案（无法判断一般占 3%~8%）。模型负责写依据——先描述图中可验证的视觉特征（带 bbox），再按「主体形态 → 材质结构 → 环境光线 → 逐一排除 → 结论」推理，点名排除另外两个并给理由。程序按 T1 规则检查（选中的必须是来源、边界和结果对得上、80~200 字、至少 2 个可验证特征、不得用图外知识 / 无依据断言、不能写「已知答案」），没过的带着问题重写，仍没过标需复核。训练样本里不带答案。链接失效、纯色图、过小的图不调模型，直接标无效。">
          <div className="form">
            <${Field} label="图片来源">
              <${Select} value=${p.file} onChange=${set('file')} style=${{ width: 280 }}
                optionList=${[{ value: '', label: 'MySQL 交付图片（已审核景区）' }, ...((meta && meta.files) || []).map((f) => ({ value: f, label: `交付文件 ${f}` }))]} />
              <${CitySelect} value=${p.city} onChange=${set('city')} cities=${cities} style=${{ width: 130 }} />
              <${Input} value=${p.scenic} onChange=${set('scenic')} placeholder="景区ID 或名称，逗号分隔（空 = 全部）" style=${{ flex: 1, minWidth: 160 }} showClear />
            <//>
            <${Field} label="数量">
              <span className="lbl">每个 POI 最多</span><${InputNumber} hideButtons value=${p.per_poi} onChange=${set('per_poi')} min=${0} style=${{ width: 80 }} suffix="张" />
              <span className="lbl">每张</span><${InputNumber} hideButtons value=${p.variants} onChange=${set('variants')} min=${1} max=${10} style=${{ width: 76 }} suffix="版" />
              <span className="lbl">本次最多</span><${InputNumber} hideButtons value=${p.limit} onChange=${set('limit')} min=${0} style=${{ width: 100 }} suffix="条" />
              <span className="lbl">并发</span><${InputNumber} hideButtons value=${p.workers} onChange=${set('workers')} min=${1} max=${64} style=${{ width: 70 }} />
              <${Tooltip} content="每版换一组干扰项；本次最多填 0 = 全部；每个 POI 最多填 0 = 不限。先每个 POI 各标 1 张，再各标第 2 张……，中途停下覆盖面也最广；再次开始接着标，不重复。"><span className="help"><${Ic.IconInfoCircle} /></span><//>
            <//>
            <${Field} label="调用模型">
              <${Input} value=${p.ai_model} onChange=${set('ai_model')} placeholder=${meta ? `需支持图片输入；空 = 设置页的 ${meta.default_model || ''}` : '模型 ID / 接入点 ID'} style=${{ flex: 1, minWidth: 180 }} showClear />
              <span className="lbl">质检没过重写</span><${InputNumber} hideButtons value=${p.retry} onChange=${set('retry')} min=${0} max=${3} style=${{ width: 70 }} suffix="次" />
            <//>
            <${Field} label="">
              ${meta && !meta.has_key ? html`<span className="lb-bad sm">还没有方舟 API Key：先到「设置 → AI 判断」填写</span>` : html`<span className="muted sm">不联网；结果写 MySQL 四张表</span>`}
              <span style=${{ flex: 1 }}></span>
              <${Button} onClick=${doPreview} loading=${busy} icon=${html`<${Ic.IconSearch} />`}>预估（不调模型）<//>
              ${running ? html`<${Button} type="danger" theme="solid" icon=${html`<${Ic.IconStop} />`} onClick=${stop} disabled=${job.cancel}>停止<//>`
                : html`<${Button} theme="solid" icon=${html`<${Ic.IconPlay} />`} onClick=${start}>开始标注<//>`}
            <//>
          </div>
        <//>
        <${Card} title=${job ? `#${job.id} ${job.type_name}` : '进度'} extra=${job && jobTag(job.status)} bodyClass="scroll">
          ${job ? html`<div>
            <div style=${{ display: 'flex', alignItems: 'center', gap: 12 }}>
              <${Progress} percent=${job.total ? pct(job.done, job.total) : 0} showInfo=${false} style=${{ flex: 1, margin: 0, height: 10 }} stroke="#6c4dff" />
              <b className="num">${fmt(job.done)} / ${fmt(job.total)}</b>
            </div>
            <div className="cs-stats">
              <span><em>选中</em><b>${fmt(stats.match || 0)}</b></span><span><em>与来源一致</em><b>${fmt(stats.consistent || 0)}</b></span>
              <span className="warn"><em>不一致</em><b>${fmt(stats.inconsistent || 0)}</b></span><span><em>无法判断</em><b>${fmt(stats.unsure || 0)}</b></span>
              <span><em>错配</em><b>${fmt(stats.mismatch || 0)}</b></span><span><em>预检无效</em><b>${fmt(stats.invalid || 0)}</b></span>
              <span className="warn"><em>需复核</em><b>${fmt(stats.review || 0)}</b></span><span className="bad"><em>失败</em><b>${fmt(stats.fail || 0)}</b></span>
              <span><em>用时</em><b>${elapsed}s</b></span>
            </div>
            ${job.error && html`<${Banner} type="danger" closeIcon=${null} description=${job.error} style=${{ marginTop: 8 }} />`}
          </div>` : html`<div className="muted">还没有任务。先「预估」看看有多少图，再「开始标注」；建议先 20 条试跑，看需复核比例。</div>`}
          <${WatermarkLine} ds="img_label" tick=${job ? `${job.id}-${job.status}` : ''} />
          ${pv && html`<div className="cs-pv"><div className="hd2">预估：<b>${fmt(pv.images)}</b> 张图（${fmt(pv.pois)} 个 POI、${fmt(pv.scenics)} 个景区），
            按每个 POI 最多 ${p.per_poi || '不限'} 张 × ${p.variants} 版计划 <b>${fmt(pv.planned)}</b> 条，已标 <b>${fmt(pv.done)}</b>，还剩 <b>${fmt(pv.left)}</b>；
            本次 <b>${fmt(p.limit ? Math.min(p.limit, pv.left) : pv.left)}</b> 条</div></div>`}
        <//>
      </div>
      <div className="row2 fill">
        <${Card} title="处理记录" sub=${st ? `本次任务最近 ${fmt(st.total_items)} 条 · 点一行看提示词和模型返回` : ''} bodyClass="flush"
          extra=${st && st.history && st.history.length > 1 && html`<${Select} size="small" value=${job && job.id} style=${{ width: 220 }} onChange=${setJobId}
            optionList=${st.history.map((x) => ({ value: x.id, label: `#${x.id} · ${(x.started || x.created || '').slice(5, 16)}` }))} />`}>
          <div className="fill" ref=${box}>${h > 0 && html`<${Table} size="small" columns=${cols} dataSource=${(st && st.items) || []} rowKey="n" pagination=${false}
            scroll=${{ y: h - 41 }} empty=${html`<${Empty} description="本次还没有处理记录；已标注的数据在「标注结果」里" />`} onRow=${(r) => ({ onClick: () => setCur(r.n), style: { cursor: 'pointer' } })} />`}</div>
        <//>
        <${Card} title="日志" className="fill" bodyClass="flush">
          <div style=${{ flex: 1, minHeight: 0, padding: '0 16px 14px', display: 'flex' }}><${LogBox} lines=${job && job.log} style=${{ flex: 1 }} /></div>
        <//>
      </div>
      <${LbRunSheet} jobId=${job && job.id} n=${cur} onClose=${() => setCur(0)} />
    </div>`;
  }

  function LabelPage({ query, cities }) {
    const task = 'img';
    const view = query.view === 'run' ? 'run' : 'list';
    const f = Object.fromEntries(LB_KEYS.map((k) => [k, query[k] || '']));
    const fkey = qs(f);
    const setQ = (patch) => go('label', { ...f, ...patch, view: view === 'run' ? 'run' : '' });
    const setK = (k) => (v) => setQ({ [k]: v || '' });
    const [kw, setKw] = useState(f.scenic);
    const [sidKw, setSidKw] = useState(f.sid);
    const [cur, setCur] = useState(-1);
    useEffect(() => { setKw(query.scenic || ''); setSidKw(query.sid || ''); setCur(-1); }, [fkey]); // eslint-disable-line
    const [meta] = usePoll(() => api('/api/label/params'), 0);
    const [sum, refreshSum] = usePoll(() => api('/api/label/summary'), 0);
    const list = useInfinite('/api/label/list', f, 50);
    const row = cur >= 0 ? list.items[cur] : null;
    const filtered = LB_KEYS.some((k) => f[k]);
    const go2 = (i) => {
      if (i < 0) return;
      if (i < list.items.length) setCur(i);
      else if (list.hasMore) { list.loadMore(); Toast.info('正在加载下一页，稍后再按一次'); }
    };
    const CLEAR_TXT = { review: ['清理需复核的标注？', '需复核的', 'review'], legacy: ['清理需按 T1 边界重标的标注？', '需按 T1 边界重标（选了干扰项、v2 盲标的无法判断 / 错配、v3 遮挡 / 同框多主体硬选来源）的', 'legacy_n'], all: ['清理全部 AI 标注数据？', '全部', 'total'] };
    const clear = (scope) => Modal.confirm({
      title: CLEAR_TXT[scope][0],
      content: `从四张表里删掉${CLEAR_TXT[scope][1]}标注（${sum ? fmt(sum[CLEAR_TXT[scope][2]]) : '?'} 条），下次开始标注会按引导标注重新标这些图。`, okText: '删除', cancelText: '取消',
      onOk: async () => { try { const r = await post('/api/label/clear', { scope }); Toast.success(`已删除 ${fmt(r.deleted)} 条`); list.reload(); refreshSum(); } catch (e) { Toast.error(e.message); } },
    });
    const cols = [
      { title: '图片', dataIndex: 'image_url', width: 84, render: (v) => html`<img className="lb-thumb" src=${v} referrerpolicy="no-referrer" loading="lazy" alt="" />` },
      { title: '来源景区', dataIndex: 'scenic_name', width: 190, render: (v, r) => html`<div className="cell-2"><div className="t ell">${v || '—'}</div>
        <div className="d ell">${[shortCity(r.city), r.poi_name !== v ? r.poi_name : ''].filter(Boolean).join(' · ')}</div></div>` },
      { title: '标注结果', dataIndex: 'label_result', width: 190, render: (v, r) => html`<div className="cell-2"><div className="ell">${lbResultTag(r)} ${r.label_result_type === 'match' ? v : ''}</div>
        <div className="d">${r.label_result_type === 'match' ? lbConsist(r.is_consistent) : r.precheck_status !== '通过' ? r.precheck_status : r.boundary_type}</div></div>` },
      { title: '3 个候选', dataIndex: 'candidates', width: 260, render: (v) => html`<div className="lb-cc">${v.map((c) => html`<div key=${c.no} className="ell sm">
        <span className=${'d-' + (LB_DEC[c.decision] || 'grey')}>${c.decision === '选中' ? '✓' : c.decision === '排除' ? '✕' : '·'}</span> ${c.no}. ${c.name}${c.role === '来源' ? html` <span className="muted">(来源)</span>` : ''}</div>`)}</div>` },
      { title: '推理描述', dataIndex: 'reasoning_text', render: (v, r) => html`<div className="cell-2"><div className="lb-2l sm" title=${v}>${v || '—'}</div>
        ${r.needs_review && r.flags.length ? html`<div className="d ell" style=${{ color: '#9a5b00' }} title=${r.flags.join('；')}>${r.flags.join('；')}</div>` : ''}</div>` },
      { title: '质检', dataIndex: 'needs_review', width: 74, render: (v, r) => tdReview(r) },
      { title: '标注时间', dataIndex: 'labeled_at', width: 100, render: tdTime },
    ];
    const s = sum || {};
    return html`<div className="page">
      <${Card} title="AI 标注" style=${{ flex: 'none' }}
        help="按《文旅标注核心任务与 AI 模型标注用例》和《标注规则 T1-T4》，让大模型代替标注员打标签，输出带推理链的训练（微调）数据。结果分四张表存 MySQL（任务结果 / 候选 / 图特征 / 推理链），这里按 label_task_id 拼起来看；导出的完整结构、微调样本也是从这四张表拼出来的。"
        sub=${s.total != null ? `共 ${fmt(s.total)} 条 · 可出微调样本 ${fmt(s.sft_n)} 条` : ''}
        extra=${html`<span className="toolbar">
          <${RadioGroup} type="button" value=${view} onChange=${(e) => go('label', e.target.value === 'run' ? { view: 'run' } : f)}>
            <${Radio} value="list">标注结果<//><${Radio} value="run">运行标注${meta && meta.running ? html` <span className="run-dot" title="运行中"></span>` : ''}<//>
          <//>
        </span>`}>
        <div className="td-bar">
          <${RadioGroup} type="button" value=${task}>
            ${LB_TASKS.map(([k, n, on]) => html`<${Tooltip} key=${k} content=${on ? n : '待接入：按同样的四表结构（任务结果 + 明细 + 推理链）接入'}><${Radio} value=${k} disabled=${!on}>${n}<//><//>`)}
          <//>
          ${s.total != null && html`<span className="lb-sum">
            <span>选中 <b>${fmt(s.match_n)}</b>${s.consistent_rate != null ? html`<em>与来源一致 ${s.consistent_rate}%</em>` : ''}</span>
            <span>无法判断 <b>${fmt(s.unsure_n)}</b>${s.unsure_rate != null ? html`<em className=${s.unsure_hint ? 'lb-bad' : ''} title=${s.unsure_hint || 'T1 自检口径：无法判断一般占 3%~8%'}>${s.unsure_rate}%</em>` : ''}</span>
            <span>错配 <b>${fmt(s.mismatch_n)}</b></span><span>无效 <b>${fmt(s.invalid_n)}</b></span>
            <span>需复核 <b className="lb-warn">${fmt(s.review)}</b></span>
            ${s.unsure_hint ? html`<span className="lb-bad sm">${s.unsure_hint}</span>` : ''}
          </span>`}
        </div>
      <//>
      ${view === 'run' ? html`<${LbRun} meta=${meta} cities=${cities} onDone=${() => { list.reload(); refreshSum(); }} />` : html`
      <${Card} title="景点图像识别 · 标注结果" className="fill" bodyClass="flush"
        sub=${list.total != null ? `${filtered ? '符合条件' : '共'} ${fmt(list.total)} 条 · 新标的在前 · 点一行看图片、候选、图特征、推理链和四张表` : ''}
        extra=${html`<span className="toolbar">
          <${Button} icon=${html`<${Ic.IconRefresh} />`} onClick=${() => { list.reload(); refreshSum(); }}>刷新<//>
          <${Dropdown} trigger="click" position="bottomRight" render=${html`<${Dropdown.Menu}>
              <${Dropdown.Item} onClick=${() => clear('review')}>清理需复核的<//><${Dropdown.Item} onClick=${() => clear('legacy')}>清理需按 T1 边界重标的<//><${Dropdown.Item} type="danger" onClick=${() => clear('all')}>清理全部<//><//>`}>
            <${Button} type="danger" theme="light" icon=${html`<${Ic.IconDelete} />`}>清理<//>
          <//>
          <${LbExportMenu} f=${f} formats=${meta && meta.formats} theme="solid" disabled=${!list.total}
            label=${`导出${filtered ? '筛选结果' : '全部'}${list.total != null ? ` ${fmt(list.total)} 条` : ''}`} />
        </span>`}>
        <div className="td-bar" style=${{ padding: '0 18px 10px' }}>
          <${CitySelect} value=${f.city} onChange=${setK('city')} cities=${cities} style=${{ width: 120 }} />
          <${Input} value=${kw} onChange=${setKw} onEnterPress=${() => setK('scenic')(kw.trim())} onClear=${() => setK('scenic')('')} showClear
            placeholder="景区ID 或名称，逗号分隔，回车" prefix=${html`<${Ic.IconSearch} />`} style=${{ width: 220 }} />
          <${Select} value=${f.result} onChange=${setK('result')} style=${{ width: 120 }}
            optionList=${[{ value: '', label: '全部结果' }, ...Object.entries(LB_RESULT).map(([k, [t]]) => ({ value: k, label: t }))]} />
          <${Select} value=${f.consistent} onChange=${setK('consistent')} style=${{ width: 130 }}
            optionList=${[{ value: '', label: '一致性不限' }, { value: 'yes', label: '与来源一致' }, { value: 'no', label: '与来源不一致' }]} />
          <${Select} value=${f.review} onChange=${setK('review')} style=${{ width: 110 }}
            optionList=${[{ value: '', label: '全部质检' }, { value: 'ok', label: '质检通过' }, { value: 'review', label: '需复核' }]} />
          <${DatePicker} value=${parseYmd(f.gen_date)} onChange=${(d) => setK('gen_date')(d ? ymd(d) : '')} placeholder="标注日期" style=${{ width: 140 }} density="compact" />
          <${Input} value=${sidKw} onChange=${setSidKw} onEnterPress=${() => setK('sid')(sidKw.trim())} onClear=${() => setK('sid')('')} showClear placeholder="label_task_id，回车" style=${{ width: 190 }} />
          ${filtered && html`<a className="sm" onClick=${() => go('label')}>清空筛选</a>`}
        </div>
        <${InfiniteTable} list=${list} columns=${cols} rowKey="id" unit="条"
          onRowClick=${(r) => setCur(list.items.indexOf(r))} rowClassName=${(r) => (row && r.id === row.id ? 'td-cur' : '')}
          emptyText=${filtered ? '没有符合条件的数据，换个筛选条件试试' : '还没有 AI 标注数据：切到「运行标注」开始'} />
      <//>
      <${LbItemSheet} row=${row} onClose=${() => setCur(-1)} pos=${row ? { i: cur, n: list.items.length, total: list.total, more: list.hasMore } : null}
        onPrev=${() => go2(cur - 1)} onNext=${() => go2(cur + 1)} />`}
    </div>`;
  }

  // ------------------------------------------------------------ 顶栏 / 侧栏
  // ------------------------------------------------------------ 字段手册：七个数据集的多模态思维链样例（完整 JSON，鼠标移到字段或连线看解释）
  const FG_COLORS = { media: '#0891b2', see: '#0d9488', span: '#65a30d', ev_p: '#7c3aed', ev_raw: '#2563eb', ev_pre: '#c026d3', out: '#ea580c', hidden: '#dc2626', id: '#71717a' };
  const FG_LAYER = {
    schema: '头部', sample_id: '头部', task: '头部', task_name: '头部', modalities: '头部',
    raw: '输入 · L1 原始记录', raw_hidden: '输入 · 隐藏字段', prelabel: '输入 · L2 预标 / 候选', media: '输入 · 媒体索引',
    perception: '思维链 · 感知', reasoning: '思维链 · 推理', output: '输出 · L3 标注结果', quality: '管理 · 质检', meta: '管理 · 元信息',
  };
  const fgGeneric = (p) => p.replace(/\[\d+\]/g, '[]');
  const fgParent = (p) => { const m = p.match(/^(.*)(\.[^.[\]]+|\[\d+\])$/); return m ? m[1] : ''; };
  const fgGet = (o, p) => {
    let cur = o;
    for (const seg of p.match(/[^.[\]]+|\[\d+\]/g) || []) {
      if (cur == null) return undefined;
      cur = seg[0] === '[' ? cur[Number(seg.slice(1, -1))] : cur[seg];
    }
    return cur;
  };
  function fgDoc(fields, path) {
    const g = fgGeneric(path);
    if (fields[g]) return fields[g];
    const p = fgGeneric(fgParent(path));
    return fields[p] && !/\[\]$/.test(p) ? { ...fields[p], inherited: true } : null;
  }
  /** 把一个 JSON 值展开成「行」：每行带具体路径，容器有开、合两行（折叠时一行）。 */
  function fgLines(v, path, key, depth, last, folded, out) {
    const comma = last ? '' : ',';
    const isObj = v && typeof v === 'object';
    if (!isObj) { out.push({ path, key, depth, val: v, comma }); return out; }
    const arr = Array.isArray(v);
    const n = arr ? v.length : Object.keys(v).length;
    const [o, c] = arr ? ['[', ']'] : ['{', '}'];
    if (!n) { out.push({ path, key, depth, empty: o + c, comma }); return out; }
    if (folded.has(path)) { out.push({ path, key, depth, fold: true, o, c, n, arr, comma }); return out; }
    out.push({ path, key, depth, open: o, n, arr });
    const ents = arr ? v.map((x, i) => [i, x]) : Object.entries(v);
    ents.forEach(([k, x], i) => fgLines(x, arr ? `${path}[${k}]` : (path ? `${path}.${k}` : k), arr ? null : k, depth + 1, i === ents.length - 1, folded, out));
    out.push({ path, depth, close: c, comma, end: true });
    return out;
  }
  function fgVal(v) {
    if (v === null) return html`<span className="jv-null">null</span>`;
    if (typeof v === 'string') return html`<span className="jv-str">"${v}"</span>`;
    if (typeof v === 'boolean') return html`<span className="jv-bool">${String(v)}</span>`;
    return html`<span className="jv-num">${String(v)}</span>`;
  }

  function FieldTip({ tip }) {
    const ref = useRef(null);
    const [pos, setPos] = useState({ left: -9999, top: -9999 });
    useEffect(() => {
      if (!tip || !ref.current) return;
      const r = ref.current.getBoundingClientRect();
      let left = tip.x + 16; let top = tip.y + 14;
      if (left + r.width > window.innerWidth - 12) left = Math.max(12, tip.x - r.width - 16);
      if (top + r.height > window.innerHeight - 12) top = Math.max(12, tip.y - r.height - 14);
      setPos({ left, top });
    }, [tip && tip.x, tip && tip.y, tip && tip.id]); // eslint-disable-line
    if (!tip) return null;
    return html`<div className="fg-tip" ref=${ref} style=${pos}>${tip.body}</div>`;
  }

  function FieldGuidePage({ query }) {
    const [d, setD] = useState(null);
    const [err, setErr] = useState(null);
    useEffect(() => { api('/api/label/field-guide').then(setD).catch((e) => setErr(e.message)); }, []);
    const task = (d && d.tasks.find((t) => t.task === query.task)) ? query.task : 'IMG';
    const tinfo = d && d.tasks.find((t) => t.task === task);
    const sid = tinfo && (tinfo.samples.find((s) => s.id === query.id) ? query.id : tinfo.samples[0].id);
    const x = d && sid && d.samples[sid];
    const fields = (d && d.fields[task]) || {};
    const allLinks = (d && sid && d.links[sid]) || [];
    const [off, setOff] = useState({});
    const [folded, setFolded] = useState(() => new Set());
    const [hover, setHover] = useState(null); // {path} | {link}
    const [tip, setTip] = useState(null);
    const [ys, setYs] = useState({});
    const [h, setH] = useState(0);
    const box = useRef(null);
    useEffect(() => { setFolded(new Set()); setHover(null); setTip(null); const sc = box.current && box.current.parentNode; if (sc) sc.scrollTop = 0; }, [sid]);
    const lines = x ? fgLines(x, '', null, 0, true, folded, []) : [];
    const links = allLinks.filter((l) => !off[l.kind]);

    // 量每一行的位置（字符串会折行，行高不固定）
    React.useLayoutEffect(() => {
      const el = box.current;
      if (!el) return undefined;
      const measure = () => {
        const m = {};
        el.querySelectorAll('.jl[data-p]').forEach((n) => { if (!n.dataset.end && !(n.dataset.p in m)) m[n.dataset.p] = n.offsetTop + 11; });
        setYs(m); setH(el.scrollHeight);
      };
      measure();
      const ro = new ResizeObserver(measure); ro.observe(el);
      return () => ro.disconnect();
    }, [sid, folded, d]);

    const anchor = (p) => { let q = p; while (q && !(q in ys)) q = fgParent(q); return q in ys ? ys[q] : null; };
    const drawn = [];
    links.forEach((l, i) => { const a = anchor(l.from); const b = anchor(l.to); if (a != null && b != null && a !== b) drawn.push({ ...l, i, a, b }); });
    drawn.sort((p, q) => Math.abs(p.a - p.b) - Math.abs(q.a - q.b));
    const lanes = [];
    drawn.forEach((l) => {
      const lo = Math.min(l.a, l.b) - 4; const hi = Math.max(l.a, l.b) + 4;
      let k = 0;
      while ((lanes[k] || []).some(([s, e]) => s < hi && lo < e)) k += 1;
      (lanes[k] = lanes[k] || []).push([lo, hi]); l.lane = k;
    });
    const LW = lanes.length > 22 ? 4 : 6;
    const GW = 18 + lanes.length * LW;

    const hp = hover && hover.path;
    const hl = hover && hover.link;
    const related = (l) => (hl ? l === hl : hp ? (l.from === hp || l.to === hp) : false);
    const anyRel = drawn.some(related);
    const ends = new Set();
    drawn.forEach((l) => { if (related(l)) { ends.add(l.from); ends.add(l.to); } });

    const fieldTip = (path, e) => {
      const f = fgDoc(fields, path) || {};
      const head = path.split(/[.[]/)[0];
      const outs = allLinks.filter((l) => l.from === path); const ins = allLinks.filter((l) => l.to === path);
      const v = fgGet(x, path);
      const body = html`<div>
        <div className="fg-tip-path">${path}</div>
        <div className="fg-tip-chips">
          ${FG_LAYER[head] && html`<span className="chip layer">${FG_LAYER[head]}</span>`}
          ${f.t && html`<span className="chip">${f.t}</span>`}${f.r ? html`<span className="chip req">必填</span>` : null}
          ${f.c && html`<span className="chip">${f.c}</span>`}
        </div>
        <div className="fg-tip-d">${f.d || '（没有说明）'}</div>
        ${f.e && html`<div className="fg-tip-e">取值：${f.e.map((z) => html`<span key=${String(z)} className=${'enum' + (z === v ? ' on' : '')}>${String(z)}</span>`)}</div>`}
        ${(outs.length || ins.length) ? html`<div className="fg-tip-links">
          ${outs.slice(0, 6).map((l, i) => html`<div key=${'o' + i}><i style=${{ background: FG_COLORS[l.kind] }}></i>→ <b>${l.to}</b>　${l.tip}</div>`)}
          ${ins.slice(0, 6).map((l, i) => html`<div key=${'i' + i}><i style=${{ background: FG_COLORS[l.kind] }}></i>← <b>${l.from}</b>　${l.tip}</div>`)}
          ${outs.length + ins.length > 12 ? html`<div className="muted">……共 ${outs.length + ins.length} 条连线</div>` : null}
        </div>` : null}
      </div>`;
      setTip({ x: e.clientX, y: e.clientY, id: 'f' + path, body });
    };
    const linkTip = (l, e) => setTip({ x: e.clientX, y: e.clientY, id: 'l' + l.i, body: html`<div>
      <div className="fg-tip-chips"><span className="chip" style=${{ color: FG_COLORS[l.kind], borderColor: FG_COLORS[l.kind] }}>${d.link_kinds[l.kind]}</span></div>
      <div className="fg-tip-d">${l.tip}</div>
      <div className="fg-tip-path">${l.from}<br />→ ${l.to}</div>
    </div>` });

    const onMove = (e) => {
      const k = e.target.closest('[data-tp]');
      if (!k) { if (hover && hover.path) { setHover(null); setTip(null); } return; }
      const p = k.dataset.tp;
      if (!hover || hover.path !== p) setHover({ path: p });
      fieldTip(p, e);
    };
    const toggle = (p) => setFolded((s) => { const n = new Set(s); if (n.has(p)) n.delete(p); else n.add(p); return n; });
    const pick = (q) => go('guide', q);

    if (err) return html`<div className="page"><${Banner} type="danger" description=${err} /></div>`;
    if (!d || !x) return html`<div className="page"><${Spin} /></div>`;

    // 右栏：媒体（图片 + bbox）
    const percIdx = hp && /^perception\[(\d+)\]/.test(hp) ? Number(hp.match(/^perception\[(\d+)\]/)[1]) : null;
    const imgs = (x.media || []).filter((m) => m.type === 'image' && m.url_path).map((m) => {
      const url = fgGet(x.raw, m.url_path);
      return { m, url, local: d.images[url], ps: x.perception.map((p, i) => ({ p, i })).filter(({ p }) => p.media === m.id) };
    });
    const texts = (x.media || []).filter((m) => m.text_path);

    return html`<div className="page fg">
      <${Card} title="字段手册" style=${{ flex: 'none' }}
        help="七个数据集的多模态思维链（ai-label/2.0）样例。中间是一条样本的完整 JSON；鼠标移到字段上看字段解释（类型、必填、取值、说明，以及它引用了谁、被谁引用），移到左侧连线上看这条引用的含义。点 ▸ 可折叠。样例由 docs/样例/build_standard_samples.py 生成并逐条校验。"
        sub=${`${d.schema} · ${Object.keys(d.samples).length} 条样例`}
        extra=${html`<${RadioGroup} type="button" value=${task} onChange=${(e) => pick({ task: e.target.value })}>
          ${d.tasks.map((t) => html`<${Radio} key=${t.task} value=${t.task}>${t.task} ${t.name}<//>`)}
        <//>`}>
        <div className="fg-bar">
          <${Select} value=${sid} style=${{ width: 300 }} onChange=${(v) => pick({ task, id: v })}
            optionList=${tinfo.samples.map((s) => ({ value: s.id, label: `${s.title}（${s.origin}）` }))} />
          <span className="muted sm">${(tinfo.samples.find((s) => s.id === sid) || {}).note}</span>
        </div>
        <div className="fg-stages">
          ${d.stages.map((s, i) => html`<div key=${s} className="fg-stage"><b>${i + 1} ${s}</b><span>${tinfo.stage_hint[i] || ''}</span></div>`)}
        </div>
      <//>
      <div className="row2 fill" style=${{ gridTemplateColumns: 'minmax(0, 1fr) 340px' }}>
        <${Card} title="完整 JSON" sub=${`${sid} · ${x.modalities.join(' + ')} · 连线 ${drawn.length}`} bodyClass="flush">
          <div className="fg-scroll" onScroll=${() => setTip(null)}>
            <div className="fg-json" ref=${box} style=${{ paddingLeft: GW }} onMouseMove=${onMove}
              onMouseLeave=${() => { setHover(null); setTip(null); }}>
              <svg className="fg-svg" width=${GW} height=${h} style=${{ width: GW }}>
                <defs>${Object.entries(FG_COLORS).map(([k, c]) => html`<marker key=${k} id=${'fga-' + k} viewBox="0 0 6 6" refX="5" refY="3" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0 L6,3 L0,6 z" fill=${c} /></marker>`)}</defs>
                ${drawn.map((l) => {
                  const lx = GW - 12 - l.lane * LW;
                  const dpath = `M ${GW - 2} ${l.a} H ${lx} V ${l.b} H ${GW - 2}`;
                  const on = related(l);
                  return html`<g key=${l.i} className=${'fg-link' + (on ? ' on' : anyRel ? ' dim' : '')}
                    onMouseEnter=${(e) => { setHover({ link: l }); linkTip(l, e); }} onMouseMove=${(e) => linkTip(l, e)}
                    onMouseLeave=${() => { setHover(null); setTip(null); }}>
                    <path d=${dpath} className="hit" />
                    <path d=${dpath} stroke=${FG_COLORS[l.kind]} markerEnd=${`url(#fga-${l.kind})`} className="ln" />
                  </g>`;
                })}
              </svg>
              ${lines.map((ln, i) => {
                const cls = 'jl' + (ends.has(ln.path) && !ln.end ? ' hl' : '') + (hp === ln.path && !ln.end ? ' cur' : '');
                const ind = { paddingLeft: ln.depth * 16 };
                const key = ln.key != null ? html`<span className="jk" data-tp=${ln.path}>"${ln.key}"</span><span className="jp">: </span>` : null;
                const idx = ln.key == null && !ln.end && ln.path && /\[\d+\]$/.test(ln.path) ? html`<span className="ji" data-tp=${ln.path}>${ln.path.match(/\[(\d+)\]$/)[1]}</span>` : null;
                const tg = (ln.open || ln.fold) ? html`<span className="tg" onClick=${() => toggle(ln.path)}>${ln.fold ? '▸' : '▾'}</span>` : html`<span className="tg"></span>`;
                if (ln.end) return html`<div key=${i} className="jl" data-p=${ln.path} data-end="1" style=${ind}><span className="tg"></span>${ln.close}${ln.comma}</div>`;
                let body;
                if (ln.open) body = html`<span className="jb" data-tp=${ln.path || undefined}>${ln.open}</span>${ln.path ? html`<span className="jc">${ln.arr ? `${ln.n} 项` : `${ln.n} 个字段`}</span>` : null}`;
                else if (ln.fold) body = html`<span className="jb fold" data-tp=${ln.path} onClick=${() => toggle(ln.path)}>${ln.o} … ${ln.arr ? `${ln.n} 项` : `${ln.n} 个字段`} ${ln.c}</span>${ln.comma}`;
                else if (ln.empty) body = html`<span className="jb" data-tp=${ln.path}>${ln.empty}</span>${ln.comma}`;
                else body = html`<span className="jvv" data-tp=${ln.path}>${fgVal(ln.val)}</span>${ln.comma}`;
                return html`<div key=${i} className=${cls} data-p=${ln.path} style=${ind}>${tg}${idx}${key}${body}</div>`;
              })}
            </div>
          </div>
        <//>
        <div className="fg-side">
          <${Card} title="连线" sub=${`${drawn.length} 条`}>
            <div className="fg-legend">
              ${Object.entries(d.link_kinds).map(([k, t]) => {
                const n = allLinks.filter((l) => l.kind === k).length;
                if (!n) return null;
                return html`<label key=${k} className=${off[k] ? 'off' : ''}><${Checkbox} checked=${!off[k]} onChange=${() => setOff((o) => ({ ...o, [k]: !o[k] }))} />
                  <i style=${{ background: FG_COLORS[k] }}></i><span className="t">${t}</span><b>${n}</b></label>`;
              })}
            </div>
            <div className="muted sm" style=${{ marginTop: 8 }}>箭头从「引用方」指向「被引用的字段」。规则类证据（type = rule）引用的是标注规则条款，不在 JSON 里，不画线。</div>
          <//>
          ${imgs.map(({ m, url, local, ps }) => html`<${Card} key=${m.id} title=${`媒体 ${m.id}`} sub=${m.role}>
            ${local ? html`<div className="fg-img">
              <img src=${local} alt=${m.role} />
              ${ps.map(({ p, i }) => {
                const b = p.region && p.region.bbox;
                const st = b ? { left: `${b[0] / 10}%`, top: `${b[1] / 10}%`, width: `${(b[2] - b[0]) / 10}%`, height: `${(b[3] - b[1]) / 10}%` } : { inset: 0 };
                return html`<div key=${p.id} className=${'bb' + (b ? '' : ' whole') + (percIdx === i ? ' on' : '')} style=${st}
                  onMouseEnter=${() => setHover({ path: `perception[${i}]` })} onMouseLeave=${() => setHover(null)}><span>${p.id}</span></div>`;
              })}
            </div>` : html`<div className="fg-img-miss">图片取不到（链接失效）<div className="ell sm">${url}</div></div>`}
            <div className="fg-percs">${ps.map(({ p, i }) => html`<div key=${p.id} className=${percIdx === i ? 'on' : ''}
              onMouseEnter=${() => setHover({ path: `perception[${i}]` })} onMouseLeave=${() => setHover(null)}>
              <b>${p.id}</b> <span className="muted">${p.aspect}</span> ${p.desc}</div>`)}</div>
          <//>`)}
          ${texts.filter((m) => m.type !== 'image').map((m) => html`<${Card} key=${m.id} title=${`媒体 ${m.id}`} sub=${m.role}>
            <div className="sm muted">文字在 raw.${m.text_path}；感知用字符区间 [start, end) 定位，quote 逐字取自原文。</div>
          <//>`)}
          ${!x.media.length ? html`<${Card} title="媒体"><div className="sm muted">本条没有媒体（纯文本 / 结构化输入）：感知层为空数组，推理证据全部指向 raw 路径或规则。</div><//>` : null}
        </div>
      </div>
      <${FieldTip} tip=${tip} />
    </div>`;
  }

  const PAGES = {
    overview: ['总览', '审核与图片采集进度'],
    review: ['核对', '快捷键 1–9 保留、Enter 审核完成、S 跳过、←/→ 翻景区'],
    images: ['图片采集', '进已审核 POI 的携程主页翻点评，把点评图片写进 MySQL'],
    data: ['数据预览', '客户景区表 + ctrip_poi_info + approval，点一行看详情'],
    gallery: ['图片预览', '按城市 / 景区 / POI 筛选，点开看大图和图片信息'],
    jobs: ['任务中心', '任务按提交顺序逐个执行；遇到登录 / 验证会停在「需要人工」'],
    cs: ['训练数据', '智能客服对话、讲解内容评价、个性化讲解：基于真实数据用大模型生成，可追溯'],
    td: ['数据查看', '已生成的训练数据（MySQL）：筛选、看完整内容、导出；刷新 / 重启都还在'],
    label: ['AI 标注', '大模型按标注规则打标签：候选、图特征、推理链，四张表存 MySQL，可导出微调样本'],
    guide: ['字段手册', '七个数据集的多模态思维链样例：完整 JSON，鼠标移到字段或连线看解释'],
    settings: ['设置', 'AI 判断、核对、图片采集的开关和参数'],
  };
  const NAV = [
    ['overview', '总览', Ic.IconHome], ['review', '核对', Ic.IconCheckboxTick], ['images', '图片采集', Ic.IconCamera],
    ['data', '数据预览', Ic.IconGridView], ['gallery', '图片预览', Ic.IconGallery], ['cs', '训练数据', Ic.IconComment], ['td', '数据查看', Ic.IconArticle], ['label', 'AI 标注', Ic.IconScan], ['guide', '字段手册', Ic.IconBookStroked], ['jobs', '任务中心', Ic.IconList],
  ];

  /** 左侧深色图标栏：导航 + 搜索 / 提醒 / 核对人（不再单独占一行顶栏，页面用满高度） */
  function Rail({ route, health, follow, onReviewer }) {
    const [kw, setKw] = useState('');
    const alerts = [];
    if (health && health.need_human) alerts.push({ text: `${health.need_human} 个任务需要人工处理（登录 / 验证）`, to: 'jobs' });
    if (follow && follow.paused) alerts.push({ text: `边核对边采集已暂停：${follow.message || '手动暂停'}`, to: 'images' });
    if (health && health.ok === false) alerts.push({ text: `数据库异常：${health.error || ''}`, to: 'overview' });
    const reviewer = (health && health.reviewer) || '';
    const search = () => { if (kw.trim()) go('data', { q: kw.trim() }); };
    return html`<nav className="rail">
      <div className="logo" title="景区 POI 数据工作台"><${Ic.IconMapPin} /></div>
      ${NAV.map(([k, t, I]) => html`<${Tooltip} key=${k} content=${t} position="right">
        <a className=${route === k ? 'on' : ''} href=${'#/' + k} aria-label=${t}><${I} /></a><//>`)}
      <span className="grow"></span>
      <${Tooltip} content="设置（AI 判断 / 核对 / 采集）" position="right"><a className=${route === 'settings' ? 'on' : ''} href="#/settings" aria-label="设置"><${Ic.IconSetting} /></a><//>
      <${Popover} trigger="click" position="rightBottom" content=${html`<div style=${{ padding: 12, width: 300 }}>
          <${Input} value=${kw} onChange=${setKw} onEnterPress=${search} autoFocus showClear placeholder="景区名 / 别名 / 景区ID，回车"
            prefix=${html`<${Ic.IconSearch} style=${{ marginLeft: 6 }} />`} /></div>`}>
        <a aria-label="搜索景区" title="搜索景区"><${Ic.IconSearch} /></a>
      <//>
      <${Popover} trigger="click" position="rightBottom" content=${html`<div style=${{ width: 320, padding: '10px 14px' }}>
          <div style=${{ fontWeight: 600, marginBottom: 4 }}>提醒</div>
          ${alerts.length ? alerts.map((x, i) => html`<div className="alert-item" key=${i} onClick=${() => go(x.to)}>${x.text}</div>`)
            : html`<div className="muted" style=${{ padding: '8px 0' }}>没有需要处理的事项</div>`}</div>`}>
        <a aria-label="提醒" title="提醒" className="bell"><${Ic.IconBell} />${alerts.length > 0 && html`<i className="dot"></i>`}</a>
      <//>
      <${Dropdown} position="rightBottom" render=${html`<${Dropdown.Menu}>
          <${Dropdown.Title}>${reviewer ? `核对人：${reviewer}` : '还没设置核对人'}<//>
          <${Dropdown.Item} icon=${html`<${Ic.IconUser} />`} onClick=${onReviewer}>设置核对人<//>
          <${Dropdown.Item} icon=${html`<${Ic.IconDownload} />`} onClick=${() => window.open('/api/export.csv')}>导出核对结果 CSV<//>
          <${Dropdown.Item} icon=${html`<${Ic.IconFile} />`} onClick=${() => window.open('/docs')}>接口文档<//>
        <//>`}>
        <span className="me" title=${reviewer || '设置核对人'}><${Avatar} size="small" style=${{ background: 'linear-gradient(135deg,#8b6cff,#e0703a)' }}>
          ${reviewer ? reviewer.slice(0, 1) : html`<${Ic.IconUser} />`}<//></span>
      <//>
    </nav>`;
  }

  function ReviewerModal({ visible, current, onClose, onSaved }) {
    const [v, setV] = useState(current || '');
    useEffect(() => { if (visible) setV(current || ''); }, [visible]); // eslint-disable-line
    const save = async () => {
      try {
        const prefs = await post('/api/rpc/prefs', { reviewer: v.trim() });
        window.dispatchEvent(new CustomEvent('hq:prefs', { detail: { reviewer: prefs.reviewer } }));
        Toast.success('已保存'); onSaved(); onClose();
      } catch (e) { Toast.error(e.message); }
    };
    return html`<${Modal} title="设置核对人" visible=${visible} onOk=${save} onCancel=${onClose} okText="保存" cancelText="取消" width=${420}>
      <${Input} value=${v} onChange=${setV} placeholder="写入审核记录的 reviewer 字段" onEnterPress=${save} autoFocus />
    <//>`;
  }

  // ------------------------------------------------------------ 应用
  function App() {
    const { path, query } = useHash();
    const route = PAGES[path] ? path : 'overview';
    const [health, refreshHealth] = usePoll(() => api('/api/health'), 5000);
    const [follow, refreshFollow] = usePoll(() => api('/api/follow'), 2000);
    const [stats] = usePoll(() => api('/api/stats'), 60000);
    const cities = stats && stats.cities;
    const [rv, setRv] = useState(false);
    const props = { query, follow, refreshFollow, cities };
    let page = null;
    if (route === 'overview') page = html`<${Overview} ...${props} />`;
    else if (route === 'images') page = html`<${ImagesPage} ...${props} />`;
    else if (route === 'data') page = html`<${DataPage} ...${props} />`;
    else if (route === 'gallery') page = html`<${GalleryPage} ...${props} />`;
    else if (route === 'jobs') page = html`<${JobsPage} ...${props} />`;
    else if (route === 'cs') page = html`<${CsPage} ...${props} />`;
    else if (route === 'td') page = html`<${TdPage} ...${props} />`;
    else if (route === 'label') page = html`<${LabelPage} ...${props} />`;
    else if (route === 'guide') page = html`<${FieldGuidePage} ...${props} />`;
    else if (route === 'settings') page = html`<${SettingsPage} refreshHealth=${refreshHealth} />`;
    useEffect(() => { document.title = `${PAGES[route][0]} · 景区 POI 数据工作台`; }, [route]);
    return html`<div className="frame">
      <${Rail} route=${route} health=${health} follow=${follow} onReviewer=${() => setRv(true)} />
      <div className="main">
        <div className="content">
          <${ReviewPage} visible=${route === 'review'} ...${props} />
          ${page}
        </div>
      </div>
      <${ReviewerModal} visible=${rv} current=${health && health.reviewer} onClose=${() => setRv(false)} onSaved=${refreshHealth} />
    </div>`;
  }

  ReactDOM.createRoot(document.getElementById('root')).render(html`<${App} />`);
})();
