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
  async function patch(path, body) {
    const r = await fetch(path, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
    if (!r.ok) throw new Error(await errText(r));
    return r.json();
  }
  async function del(path) { const r = await fetch(path, { method: 'DELETE' }); if (!r.ok) throw new Error(await errText(r)); return r.json(); }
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
    const patch = (pred, fn) => setSt((s) => ({ ...s, items: s.items.map((x) => (pred(x) ? { ...x, ...fn(x) } : x)) }));  // 本地改几条（如打码区保存后）
    return { ...st, hasMore, loadMore: () => load(false), reload: () => load(true), remove, patch };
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
        ${h > 0 && html`<${Table} size="middle" columns=${columns} dataSource=${list.items} rowKey=${rowKey} pagination=${false}
          scroll=${{ y: Math.max(80, h - 41) }} loading=${list.loading && !list.items.length}
          onRow=${onRowClick ? (r) => ({ onClick: (e) => { if (!(e.target.closest && e.target.closest('.semi-checkbox, .semi-table-column-selection'))) onRowClick(r); }, className: rowClassName ? rowClassName(r) : undefined }) : undefined}
          rowSelection=${rowSelection} empty=${html`<${Empty} description=${list.error || emptyText} />`} />`}
      </div>
      <div className="table-foot">${listFoot(list, unit)}</div>
    </div>`;
  }

  // ------------------------------------------------------------ 提示与反馈：说明气泡、要点列表、确认框、消息、错误说明（全站统一）
  /** 说明文字 → 要点：数组原样；长字符串按「。；」切成几条；短的一段 */
  function helpItems(t) {
    if (!t) return [];
    if (Array.isArray(t)) return t.filter(Boolean);
    if (typeof t !== 'string') return [t];
    const parts = t.split(/(?<=[。；])\s*/).map((x) => x.replace(/[。；]$/, '')).filter((x) => x.trim());
    return t.length > 50 && parts.length > 1 ? parts : [t];
  }
  /** 标题旁的 ⓘ：浅色卡片，note 是一句话概括，text 是要点（数组或长句自动分条） */
  function Help({ text, note, title, position = 'bottomLeft' }) {
    const items = helpItems(text);
    const body = html`<div className="help-pop">
      ${title && html`<div className="t">${title}</div>`}
      ${note && html`<div className="lead">${note}</div>`}
      ${items.length > 1 ? html`<ul>${items.map((x, i) => html`<li key=${i}>${x}</li>`)}</ul>` : items.length ? html`<div className="one">${items[0]}</div>` : ''}
    </div>`;
    return html`<${Popover} content=${body} position=${position} showArrow trigger="hover" mouseEnterDelay=${60} mouseLeaveDelay=${120} zIndex=${1100}>
      <span className="help"><${Ic.IconInfoCircle} /></span><//>`;
  }

  /** 要点列表：[[图标, 文字, 'bad' | 'run' | 'ok']]，确认框、弹窗说明都用它 */
  const PT_IC = { del: 'IconDelete', redo: 'IconRefresh', keep: 'IconShield', run: 'IconPlay', img: 'IconImage', info: 'IconInfoCircle', warn: 'IconAlertTriangle',
    db: 'IconServer', key: 'IconKey', time: 'IconClock', stop: 'IconStop', ok: 'IconTick', copy: 'IconCopy', file: 'IconFile', link: 'IconLink' };
  function Points({ items, style }) {
    const list = (items || []).filter(Boolean);
    if (!list.length) return null;
    return html`<ul className="pts" style=${style}>${list.map(([ic, t, cls], i) => {
      const C = Ic[PT_IC[ic] || ic] || Ic.IconInfoCircle;
      return html`<li key=${i} className=${cls || ''}><i><${C} /></i><span>${t}</span></li>`;
    })}</ul>`;
  }

  /** 确认框：标题一句话 + 几条要点；danger 时按钮红色 */
  function confirmBox({ title, points, extra, okText = '确定', danger = false, onOk }) {
    return Modal.confirm({
      title, width: 460, className: 'pts-modal', okText, cancelText: '取消',
      icon: danger ? html`<span className="pts-ic bad"><${Ic.IconAlertTriangle} /></span>` : html`<span className="pts-ic"><${Ic.IconHelpCircle} /></span>`,
      okButtonProps: danger ? { type: 'danger', theme: 'solid' } : { theme: 'solid' },
      content: html`<div><${Points} items=${points} />${extra || ''}</div>`,
      onOk,
    });
  }

  /** 错误 → 看得懂的说明：{ title 归类, detail 说明, raw 原始信息（技术细节） } */
  function friendlyErr(e) {
    const m = String((e && e.message) || e || '').trim();
    const strip = (x) => x.replace(/^(?:[A-Za-z_][\w.]*(?:Error|Exception|Warning)|HTTPException)\s*:\s*/, '');
    if (/Failed to fetch|NetworkError|Load failed|ERR_CONNECTION/i.test(m)) return { title: '连不上工作台服务', detail: '服务可能停了或正在重启，稍后刷新页面再试' };
    if (/Can't connect to MySQL|Lost connection to MySQL|\(2003|\(2013|Connection refused/i.test(m)) return { title: '连不上数据库', detail: '确认数据库在运行，或到「设置 → 数据源」核对地址和端口', raw: m };
    if (/Access denied for user/i.test(m)) return { title: '数据库拒绝登录', detail: '用户名或密码不对，到「设置 → 数据源」修改', raw: m };
    if (/Unknown database/i.test(m)) return { title: '库不存在', detail: '目标库还没建，或库名写错了', raw: m };
    if (/^(502|503|504)\b|Bad Gateway|Service Unavailable/i.test(m)) return { title: '服务暂时不可用', detail: '稍后再试', raw: m };
    if (/^500 Internal Server Error$/i.test(m)) return { title: '服务内部出错', detail: '到「任务中心」或服务日志里看具体原因', raw: m };
    if (/^404 Not Found$/i.test(m)) return { title: '找不到', detail: '要找的内容可能已被删除，刷新页面再试', raw: m };
    if (/timed? ?out|超时/i.test(m)) return { title: '超时了', detail: strip(m), raw: strip(m) !== m ? m : null };
    const d = strip(m) || '未知错误';
    return { detail: d, raw: d !== m ? m : null };
  }
  const tmsg = (t, d) => (d ? html`<div className="tmsg"><b>${t}</b><div>${d}</div></div>` : t);
  /** 消息：标题一句话 + 可选说明；出错时归类成看得懂的原因 */
  const say = {
    ok: (t, d) => Toast.success({ content: tmsg(t, d), duration: d ? 4 : 2.5 }),
    info: (t, d) => Toast.info({ content: tmsg(t, d), duration: d ? 4 : 3 }),
    warn: (t, d) => Toast.warning({ content: tmsg(t, d), duration: 4 }),
    err: (e, t = '操作失败') => {
      const f = friendlyErr(e);
      Toast.error({ content: tmsg(t, f.title ? `${f.title}：${f.detail}` : f.detail), duration: 6 });
    },
  };

  /** 区块里的错误 / 提醒：标题 + 看得懂的原因 + 可展开的技术细节 + 可选「重试」 */
  function Notice({ type = 'danger', title, err, children, onRetry, style }) {
    const f = err != null ? friendlyErr(err) : null;
    const desc = f ? (f.title ? html`<b>${f.title}</b>：${f.detail}` : f.detail) : children;
    return html`<div className=${'notice ' + type} style=${style}>
      <i>${type === 'danger' ? html`<${Ic.IconAlertCircle} />` : type === 'warning' ? html`<${Ic.IconAlertTriangle} />` : type === 'success' ? html`<${Ic.IconTickCircle} />` : html`<${Ic.IconInfoCircle} />`}</i>
      <div className="nb">
        ${title && html`<div className="nt">${title}</div>`}
        ${desc && html`<div className="nd">${desc}</div>`}
        ${f && f.raw && html`<details><summary>技术细节</summary><code>${f.raw}</code></details>`}
      </div>
      ${onRetry && html`<${Button} size="small" onClick=${onRetry}>重试<//>`}
    </div>`;
  }
  // 字段的说明一律收进标签旁的 ⓘ（help：字符串或数组），控件那一行只放控件和必要的单位词
  function Field({ label, help, children }) {
    return html`<label className="f-l">${label}${help && html`<${Help} text=${help} />`}</label><div className="f-c">${children}</div>`;
  }
  /** 弹窗 / 小标题带 ⓘ：说明收进去，标题行只留名字 */
  const ttl = (text, help, title) => html`<span className="ttl">${text}${help && html`<${Help} text=${help} title=${title} />`}</span>`;
  const ptText = (items) => items.filter(Boolean).map((x) => (Array.isArray(x) ? x[1] : x));
  // sub 只放简短的数字 / 状态；说明性文字放 note / help，收进标题旁的 ⓘ
  function Card({ id, title, sub, note, help, extra, children, className = '', bodyClass = '', style }) {
    return html`<div id=${id} className=${'card ' + className} style=${style}>
      ${(title || extra) && html`<div className="hd"><h3>${title}</h3>${(help || note) && html`<${Help} text=${help} note=${note} />`}${sub && html`<span className="sub">${sub}</span>`}<span className="grow"></span>${extra}</div>`}
      <div className=${'bd ' + bodyClass}>${children}</div>
    </div>`;
  }

  function Stat({ icon, color, k, v, s }) {
    return html`<div className="stat"><div className=${'ic ' + color}>${icon}</div>
      <div style=${{ minWidth: 0 }}><div className="k">${k}</div><div className="v">${v}</div>${s && html`<div className="s">${s}</div>`}</div></div>`;
  }

  // ------------------------------------------------------------ 状态标签：圆角 + 前置图标（Semi 表格示例的样式），图标按颜色给默认，也可单独指定
  const ST_ICON = { green: 'IconTickCircle', violet: 'IconTickCircle', cyan: 'IconTickCircle', red: 'IconAlertCircle', orange: 'IconAlertTriangle',
    amber: 'IconHelpCircle', blue: 'IconPlayCircle', 'light-blue': 'IconClock', grey: 'IconMinusCircle' };
  const stTag = (color, text, icon) => { const I = Ic[icon || ST_ICON[color]] || Ic.IconMinusCircle;
    return html`<${Tag} shape="circle" size="small" color=${color} prefixIcon=${html`<${I} />`} style=${{ userSelect: 'text' }}>${text}<//>`; };
  /** 标签 + 鼠标移上去显示原因（需复核 / 失败时说清楚要看什么） */
  const whyTip = (tag, title, items) => (items && items.length ? html`<${Tooltip} position="right" style=${{ maxWidth: 420 }} content=${html`<div className="why-tip">
      <b>${title}</b>${items.map((x, i) => html`<div key=${i}>· ${x}</div>`)}</div>`}><span style=${{ cursor: 'help' }}>${tag}</span><//>` : tag);
  function scenicTag(x) {
    if (Number(x.approval) === 1) {
      if (/^AI审核/.test(x.note || '')) return html`<${Tooltip} content=${x.note}><span>${stTag('cyan', 'AI 通过')}</span><//>`;
      return /^自动审核/.test(x.note || '') ? stTag('green', '自动通过') : stTag('violet', '人工通过');
    }
    if (x.status === 'skip') return stTag('orange', '已跳过', 'IconClear');
    return stTag('grey', '待核对', 'IconClock');
  }
  function collectTag(x) {
    if (!x.collect) return html`<${Text} type="quaternary">—<//>`;
    if (x.collect === 'done') return stTag('green', '已采');
    if (x.collect === 'partial') return stTag('orange', `部分 ${x.collect_n}/${x.pois.length}`, 'IconPieChart2Stroked');
    return stTag('grey', '未采');
  }
  const CRAWL_ST = { done: ['green', '完成'], empty: ['grey', '无图'], limited: ['orange', '疑似限流'], interrupted: ['blue', '中断待续'], partial: ['orange', '部分'], failed: ['red', '失败'], running: ['blue', '采集中'] };
  const crawlTag = (s) => { const [c, t] = CRAWL_ST[s] || ['grey', s || '—']; return stTag(c, t); };
  const JOB_ST = { queued: ['grey', '排队中'], running: ['blue', '运行中'], done: ['green', '完成'], failed: ['red', '失败'], cancelled: ['grey', '已取消'], need_human: ['orange', '需要人工'] };
  const jobTag = (s) => { const [c, t] = JOB_ST[s] || ['grey', s]; return stTag(c, t, { queued: 'IconClock', cancelled: 'IconStop', need_human: 'IconUser' }[s]); };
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
      if (r.skipped) say.ok('已跳到下一个 POI'); else say.info('现在没有在采的 POI');
    } catch (e) { say.err(e, '跳过失败'); }
    if (refresh) refresh();
  }
  async function setFollow(body, refresh) {
    try { await post('/api/follow', body); } catch (e) { say.err(e, '边核对边采集设置没改成'); }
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
      <${Help} note="核对通过一个景区，就自动去采它的图片" text=${['审核通过的景区（含规则自动通过、AI 通过）自动排队', '后台另开一个标签页，翻携程 POI 的点评，把图片写进 MySQL', '数字是本次启动以来的累计，重启后从 0 开始']} />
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

  // ------------------------------------------------------------ 日志：终端风格，实时滚动
  const LOG_ERR = /失败|错误|出错|异常|报错|Error|Exception|Traceback|超时|没返回|断开|连不上|拒绝|不对|没有.*Key/;
  const LOG_WARN = /需复核|暂停|限流|冷却|跳过|重试|停止|中断|警告|注意|不合格|不一致|没时间/;
  const LOG_OK = /完成|成功|通过|已保存|已写入|已就绪|全部完成|接着跑/;
  const LOG_DBG = /MySQL|^(候选|读取|查询|配置|参数|SQL|请求|响应)|：模型 /;
  const LOG_PROG = /^(进度 [\d,]+ \/|取第 \d|续跑：)/;  // 进度、取批、续跑扫描：普通信息（里面的「失败 0」不算出错）
  const logLevel = (m0) => {
    if (/^[-—=]{2,}|^[①②③④⑤]/.test(m0)) return 'sec';
    if (LOG_PROG.test(m0)) return '';
    const m = m0.replace(/(失败|需复核|跳过[^\d，,；）)]*)\s*0(?![\d,.])/g, '');  // 「失败 0」「需复核 0」这类计数为 0 不算
    return LOG_ERR.test(m) ? 'err' : LOG_WARN.test(m) ? 'warn' : LOG_OK.test(m) ? 'ok' : LOG_DBG.test(m) ? 'dbg' : '';
  };
  const LOG_TAG = { err: 'ERROR', warn: 'WARN', dbg: 'DEBUG' };
  /** 一行消息：数字、引号里的名字、路径 / 表名 高亮 */
  function logMsg(m) {
    const out = [];
    const re = /(「[^」]{1,40}」|\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b|#\d+|(?<![\w.\-/])\d[\d,]*(?:\.\d+)?%?(?![\w\-/]))/g;
    let i = 0, x, k = 0;
    while ((x = re.exec(m))) {
      if (x.index > i) out.push(m.slice(i, x.index));
      const t = x[0];
      out.push(html`<span key=${k++} className=${t[0] === '「' ? 'q' : /^[a-z]/.test(t) ? 'id' : 'n'}>${t}</span>`);
      i = x.index + t.length;
    }
    if (i < m.length) out.push(m.slice(i));
    return out;
  }
  /** 复制文字：优先 clipboard API；用局域网 IP 打开（非安全上下文）时退回 execCommand */
  async function copyText(text, ok = '已复制') {
    try {
      if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(text);
      else {
        const ta = document.createElement('textarea');
        ta.value = text; ta.style.cssText = 'position:fixed;top:-9999px;opacity:0';
        document.body.appendChild(ta); ta.select();
        const done = document.execCommand('copy'); ta.remove();
        if (!done) throw new Error('copy');
      }
      say.ok(ok);
    } catch (e) { say.warn('没能复制', '浏览器不允许网页写剪贴板，手动选中文字复制'); }
  }

  const logParse = (l) => {
    const m = /^(\d\d:\d\d:\d\d)\s?(.*)$/s.exec(l);
    const msg = (m ? m[2] : l), lv = logLevel(msg);
    return { ts: m ? m[1] : '', msg, flat: msg.replace(/\s*\n\s*/g, ' '), lv, tag: LOG_TAG[lv] || 'INFO' };
  };
  const logLine = (x) => [x.ts, x.tag, x.flat].filter(Boolean).join(' ');

  /** lines：字符串数组（行首可带 HH:MM:SS 时间）；live：在跑（显示闪烁光标、标题栏绿点）。贴底时自动跟随，往上翻就不打扰，右下角可回到底部。
   *  一条一行不折行；鼠标停在行上：右侧出「复制」（复制整行：时间 级别 内容），行被截断时稍停一下浮出整行全文（只看，不挡鼠标）。 */
  function LogBox({ lines, style, live, title = '日志' }) {
    const ref = useRef(null), termRef = useRef(null), timer = useRef(0);
    const [stick, setStick] = useState(true);
    const [hov, setHov] = useState(null); // { i, top, h, cut, pop }
    const list = lines || [];
    useEffect(() => { const el = ref.current; if (el && stick) el.scrollTop = el.scrollHeight; }, [list.length, list[list.length - 1], stick]);
    useEffect(() => () => clearTimeout(timer.current), []);
    const leave = () => { clearTimeout(timer.current); setHov(null); };
    const onScroll = () => { const el = ref.current; if (el) setStick(el.scrollHeight - el.scrollTop - el.clientHeight < 40); leave(); };
    const enter = (i, e) => {
      const row = e.currentTarget, body = ref.current, term = termRef.current;
      if (!body || !term) return;
      const top = row.getBoundingClientRect().top - term.getBoundingClientRect().top;
      const msg = row.querySelector('.msg');
      const cut = !!msg && msg.getBoundingClientRect().right > body.getBoundingClientRect().left + body.clientWidth - 40;
      clearTimeout(timer.current);
      setHov({ i, top, h: row.offsetHeight, cut, pop: false });
      if (cut) timer.current = setTimeout(() => setHov((o) => (o && o.i === i ? { ...o, pop: true } : o)), 450);
    };
    const cur = hov && list[hov.i] != null ? logParse(list[hov.i]) : null;
    const termH = termRef.current ? termRef.current.clientHeight : 0;
    const below = hov && hov.top < termH * 0.55; // 上半截往下弹，下半截往上弹
    return html`<div className="term" style=${style} ref=${termRef} onMouseLeave=${leave}>
      <div className="term-bar"><i></i><i></i><i></i><span className="tt">${title}</span>
        ${live ? html`<span className="live"><b></b>实时</span>` : ''}<span className="grow"></span>
        <span className="cnt">${fmt(list.length)} 行</span>
        <${Tooltip} content="复制全部日志"><a onClick=${() => copyText(list.join('\n'), `已复制 ${fmt(list.length)} 行`)}><${Ic.IconCopy} size="small" /></a><//></div>
      <div className="term-body" ref=${ref} onScroll=${onScroll}>
        ${list.length ? list.map((l, i) => {
          const x = logParse(l);
          return html`<div key=${i} className=${'tl ' + x.lv + (hov && hov.i === i ? ' hov' : '')} onMouseEnter=${(e) => enter(i, e)}>
            ${x.ts && html`<span className="ts">${x.ts}</span>`}<span className=${'lv ' + x.tag.toLowerCase()}>${x.tag}</span><span className="msg">${logMsg(x.flat)}</span></div>`;
        }) : html`<div className="tl empty">暂无日志</div>`}
        ${live && html`<div className="tl"><span className="cursor"></span></div>`}
      </div>
      ${cur && html`<a className="term-copy" style=${{ top: hov.top + (hov.h - 22) / 2 }} onClick=${() => copyText(logLine(cur), '已复制这一行')}>
        <${Ic.IconCopy} size="small" />复制</a>`}
      ${cur && hov.pop && html`<div className=${'term-pop ' + cur.lv} style=${below ? { top: hov.top + hov.h + 4 } : { bottom: termH - hov.top + 4 }}>
        <div className="hd">${cur.ts && html`<span className="ts">${cur.ts}</span>`}<span className=${'lv ' + cur.tag.toLowerCase()}>${cur.tag}</span>
          <span className="grow"></span><span className="muted">${fmt(cur.flat.length)} 字 · 点右侧「复制」复制整行</span></div>
        <div className="bd">${logMsg(cur.flat)}</div></div>`}
      ${!stick && list.length > 0 && html`<a className="term-down" onClick=${() => setStick(true)}><${Ic.IconArrowDown} size="small" /> 回到底部</a>`}
    </div>`;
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
      { title: '省份', dataIndex: 'province', width: 80, render: (v) => html`<div className="ell muted" title=${v || ''}>${(v || '').replace(/(省|市|自治区|壮族|回族|维吾尔)+$/, '')}</div>` },
      { title: '城市', dataIndex: 'city', width: 110, render: (v) => html`<div className="ell" title=${v}>${shortCity(v)}</div>` },
      { title: '景区', dataIndex: 'n', width: 80, align: 'right', sorter: (a, b) => (Number(a.n) || 0) - (Number(b.n) || 0), render: fmt },
      { title: '审核进度', dataIndex: 'reviewed', sorter: (a, b) => rate(a) - rate(b), render: (v, r) => html`<div style=${{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <div className="bar-track" style=${{ flex: 1 }}><i style=${{ width: `${Math.min(100, rate(r))}%` }}></i></div>
          <span className="nw" style=${{ minWidth: 70, textAlign: 'right' }}><b>${fmt(v || 0)}</b><span className="muted">/${fmt(r.n)}</span></span></div>` },
      { title: '跳过', dataIndex: 'skipped', width: 76, align: 'right', sorter: (a, b) => (Number(a.skipped) || 0) - (Number(b.skipped) || 0), render: (v) => fmt(v || 0) },
      { title: '已采 POI', dataIndex: 'pois', width: 100, align: 'right', sorter: (a, b) => (Number(a.pois) || 0) - (Number(b.pois) || 0), render: fmt },
      { title: '图片', dataIndex: 'images', width: 84, align: 'right', sorter: (a, b) => (Number(a.images) || 0) - (Number(b.images) || 0), render: fmt },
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
          <div style=${{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0, minWidth: 0 }}>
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
      <${Card} title="各城市进度" sub=${`${fmt(cities.length)} 个城市`} note="点一行看该城市的景区" bodyClass="flush">
        <div className="fill" ref=${box}>${h > 0 && html`<${Table} size="middle" columns=${cityCols} dataSource=${cities} rowKey="city"
          pagination=${false} scroll=${{ y: h - 41 }} loading=${!ov} onRow=${(r) => ({ onClick: () => go('data', { city: r.city }), style: { cursor: 'pointer' } })} />`}</div>
      <//>
      <div className="ov-bottom-right">
        <${Card} title="正在采集" bodyClass="scroll" style=${{ maxHeight: 260 }}>
          <div style=${{ marginBottom: 10 }}><${FollowControls} follow=${follow} refresh=${refreshFollow} /></div>
          ${follow && follow.paused && follow.message && html`<${Notice} type="warning" title="边核对边采集已暂停" style=${{ marginBottom: 8 }}>${follow.message}<//>`}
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
          : followState(follow)[0] === 'orange' ? html`<${Text} type="warning" size="small">${followState(follow)[2]}<//>` : ''}</div>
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
        say.ok(`采集任务 #${j.id} 已提交`, '在「任务中心」看进度和日志');
        refreshFollow();
      } catch (e) { say.err(e, '采集任务没提交'); }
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
          note="已审核景区保留的每个 POI，翻点评把图片写进 MySQL"
          help=${['逐页翻携程主页的点评，图片连同点评内容一起存', '采过的 POI 自动跳过；没有图片的记为「无图」，马上换下一个', '数字填 0 = 不限']}>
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
            <${Field} label="换下一个" help="连续几页没有新图片就换下一个 POI">
              <span className="lbl">连续无新图</span><${InputNumber} hideButtons value=${p.empty_pages} onChange=${set('empty_pages')} min=${0} style=${{ width: 96 }} suffix="页" />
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
            ${follow && follow.paused && follow.message && html`<${Notice} type="warning" title="边核对边采集已暂停" style=${{ marginBottom: 8 }}>${follow.message}<//>`}
            <${CrawlNow} active=${follow && follow.active} refresh=${refreshFollow} />
          </div>
          <div style=${{ flex: 1, minHeight: 90, padding: '0 18px 16px', display: 'flex' }}><${LogBox} lines=${follow && follow.log} live=${!!(follow && follow.current)} title="边核对边采集" style=${{ flex: 1 }} /></div>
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

  // ------------------------------------------------------------ 景区数据
  function DataPage({ query, cities }) {
    const init = () => ({ city: query.city || '', status: query.status || 'all', grade: query.grade || '', q: query.q || '' });
    const [f, setF] = useState(init);
    const [kw, setKw] = useState(query.q || '');
    useEffect(() => { setF(init()); setKw(query.q || ''); }, [query.city, query.status, query.grade, query.q]); // eslint-disable-line
    const list = useInfinite('/api/scenic_table', f, 50);
    const [cur, setCur] = useState(null);
    const cols = [
      { title: '景区', dataIndex: 'name', render: (v, r) => html`<div className="cell-2 clip"><div className="t ell" title=${v}>${v}</div><div className="d num">${r.id}</div></div>` },
      { title: '城市 / 区县', dataIndex: 'city', width: 170, render: (v, r) => html`<div className="cell-2 clip"><div className="ell" title=${v || ''}>${shortCity(v) || '—'}</div><div className="d ell" title=${r.district || ''}>${r.district || '—'}</div></div>` },
      { title: '等级', dataIndex: 'grade', width: 72, render: (v) => v || html`<span className="muted">—</span>` },
      { title: '状态', dataIndex: 'status', width: 110, render: (v, r) => scenicTag(r) },
      { title: '保留的携程 POI', dataIndex: 'pois', render: (v) => html`<div className="tags">${(v || []).slice(0, 4).map((p) => html`<${Tag} key=${p.poiId} size="small" color="violet" type="light">${p.poiName}${p.images ? ` · ${p.images}` : ''}<//>`)}
          ${(v || []).length > 4 && html`<${Tag} size="small" color="grey">+${v.length - 4}<//>`}${!(v || []).length && html`<${Text} type="quaternary">—<//>`}</div>` },
      { title: '图片采集', dataIndex: 'collect', width: 120, render: (v, r) => collectTag(r) },
      { title: '图片', dataIndex: 'images', width: 80, align: 'right', render: fmt },
      { title: '核对', dataIndex: 'updated_at', width: 130, render: (v, r) => (!v && !r.reviewer ? html`<span className="muted">—</span>` : html`<div className="cell-2"><div className="ell">${r.reviewer || (/^自动审核/.test(r.note || '') ? 'auto' : '—')}</div>
          <div className="d num nw" title=${v || ''}>${(v || '').slice(5, 16)}</div></div>`) },
    ];
    const setK = (k) => (v) => setF((o) => ({ ...o, [k]: v }));
    return html`<div className="page">
      <${Card} title="景区列表" sub=${list.total != null ? `共 ${fmt(list.total)} 个景区` : ''} className="fill" bodyClass="flush"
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

  // ------------------------------------------------------------ 图片库
  const MASK_TYPES = ['人脸', '人像', '车牌', '其他'];
  const maskState = (x) => (x.mask_qty == null ? '还没检测人脸' : x.mask_qty < 0 ? '图片打不开，没检测' : x.mask_qty === 0 ? '没有人脸，不用打码'
    : `${x.mask_qty} 处打码 · ${x.mask_source === 'manual' ? '人工改过' : '自动检测'}`);
  /** 图片 + 打码区：打码区按 0~1000 归一化坐标盖一层模糊；edit 时可在图上拖框添加、点 × 删除 */
  function MaskedImg({ src, regions, fit = 'cover', reveal = false, edit = false, onChange, onError, lazy }) {
    const ref = useRef(null);
    const [g, setG] = useState(null);
    const [draft, setDraft] = useState(null);
    // 量出图片在容器里实际画在哪（cover 裁掉边、contain 留白边），打码层按这个位置铺。
    // 量的结果带上 src：换图后旧的位置作废；图从缓存秒出（onLoad 比 effect 早）也会在 effect 里补量一次。
    const measure = () => {
      const el = ref.current; const img = el && el.querySelector('img');
      if (!img || !img.complete || !img.naturalWidth || !el.clientWidth) return;
      const cw = el.clientWidth, ch = el.clientHeight, nw = img.naturalWidth, nh = img.naturalHeight;
      const k = fit === 'cover' ? Math.max(cw / nw, ch / nh) : Math.min(cw / nw, ch / nh);
      const s = img.getAttribute('src');
      setG((o) => (o && o.s === s && Math.abs(o.w - nw * k) < 0.5 && Math.abs(o.h - nh * k) < 0.5 && Math.abs(o.ox - (cw - nw * k) / 2) < 0.5
        ? o : { s, ox: (cw - nw * k) / 2, oy: (ch - nh * k) / 2, w: nw * k, h: nh * k }));
    };
    useEffect(() => {
      const el = ref.current;
      if (!el || !window.ResizeObserver) return undefined;
      const ro = new ResizeObserver(() => measure()); ro.observe(el);
      return () => ro.disconnect();
    }, [fit]); // eslint-disable-line
    useEffect(() => { measure(); }, [src, fit]); // eslint-disable-line
    const pos = (b) => ({ left: `${b[0] / 10}%`, top: `${b[1] / 10}%`, width: `${(b[2] - b[0]) / 10}%`, height: `${(b[3] - b[1]) / 10}%` });
    const down = (e) => {
      if (!edit || !g || e.button !== 0) return;
      e.preventDefault(); e.stopPropagation();
      const r = ref.current.getBoundingClientRect();
      const pt = (ev) => [Math.round(Math.min(1000, Math.max(0, ((ev.clientX - r.left - g.ox) / g.w) * 1000))),
        Math.round(Math.min(1000, Math.max(0, ((ev.clientY - r.top - g.oy) / g.h) * 1000)))];
      const a = pt(e); let d = [...a, ...a]; setDraft(d);
      const mv = (ev) => { const b = pt(ev); d = [a[0], a[1], b[0], b[1]]; setDraft(d); };
      const up = () => {
        window.removeEventListener('mousemove', mv); window.removeEventListener('mouseup', up); setDraft(null);
        const bb = [Math.min(d[0], d[2]), Math.min(d[1], d[3]), Math.max(d[0], d[2]), Math.max(d[1], d[3])];
        if (bb[2] - bb[0] >= 10 && bb[3] - bb[1] >= 10) onChange([...(regions || []), { bbox: bb, type: '人脸', src: 'manual' }]);
      };
      window.addEventListener('mousemove', mv); window.addEventListener('mouseup', up);
    };
    const dn = draft && [Math.min(draft[0], draft[2]), Math.min(draft[1], draft[3]), Math.max(draft[0], draft[2]), Math.max(draft[1], draft[3])];
    return html`<div className=${'mimg fit-' + fit} ref=${ref}>
      <img src=${src} referrerPolicy="no-referrer" loading=${lazy ? 'lazy' : undefined} onLoad=${measure} onError=${onError} alt="" draggable=${false} />
      ${g && g.s === src && ((regions || []).length || edit) ? html`<div className=${'mlayer' + (edit ? ' edit' : '')} onMouseDown=${down}
          style=${{ left: g.ox, top: g.oy, width: g.w, height: g.h }}>
        ${(regions || []).map((r, i) => html`<div key=${i} className=${'mreg' + (reveal ? ' reveal' : '') + (edit ? ' editing' : '')} style=${pos(r.bbox)}>
          ${edit && html`<span className="t">${i + 1} · ${r.type || '人脸'}</span>
            <button className="x" title="删除这个打码区" onMouseDown=${(e) => e.stopPropagation()}
              onClick=${(e) => { e.stopPropagation(); onChange(regions.filter((_, k) => k !== i)); }}><${Ic.IconClose} size="small" /></button>`}</div>`)}
        ${dn && html`<div className="mreg draft" style=${pos(dn)}></div>`}
      </div>` : ''}
    </div>`;
  }

  /** 标注列表里的小图：有打码区就盖上（打码区按原图算，小图用的也是原图，cover 裁切由 MaskedImg 换算） */
  const lbThumb = (src, regions) => ((regions || []).length
    ? html`<div className="lb-thumb"><${MaskedImg} lazy src=${src} regions=${regions} /></div>`
    : html`<img className="lb-thumb" src=${src} referrerpolicy="no-referrer" loading="lazy" alt="" />`);

  function Thumb({ x, onOpen, selecting, selected, onToggle }) {
    const [bad, setBad] = useState(false);
    const masked = x.mask_qty > 0;
    return html`<div className=${'ph' + (selecting ? ' selecting' : '') + (selected ? ' selected' : '')}
        onClick=${(e) => (selecting ? onToggle(e) : onOpen())} title=${`${x.scenic_name} / ${x.poi_name}`}>
      <span className="pick" title=${selected ? '取消选择' : '选择（Shift 连选）'} onClick=${(e) => { e.stopPropagation(); onToggle(e); }}></span>
      ${bad ? html`<div className="broken"><div><${Ic.IconImage} size="extra-large" /><div>图片加载失败</div></div></div>`
        // 打码区是按原图（W_640）算的；缩略图是裁过的，套上去会偏，所以打过码的小图直接用原图
        : html`<${MaskedImg} lazy src=${masked ? x.image_url : (x.image_thumb_url || x.image_url)} regions=${masked ? x.mask_regions : null} onError=${() => setBad(true)} />`}
      ${x.review_score != null && html`<span className="score">★ ${x.review_score}</span>`}
      ${masked && html`<span className="mbadge" title=${maskState(x)}><${Ic.IconEyeClosed} size="small" /> 已打码</span>`}
      <div className="cap"><b>${x.poi_name}</b><span>${x.scenic_name} · ${(x.review_publish_time || '').slice(0, 10)}</span></div>
    </div>`;
  }

  /** 大图 + 右侧图片信息；← → 翻页，Esc 关闭，翻到已加载的末尾会自动加载下一页 */
  function Viewer({ list, index, setIndex, onClose, onDelete }) {
    const x = list.items[index];
    const [bad, setBad] = useState(false);
    const [edit, setEdit] = useState(null);  // 编辑中的打码区（null = 没在编辑）
    const [reveal, setReveal] = useState(false);
    const [mbusy, setMbusy] = useState('');
    useEffect(() => { setBad(false); setEdit(null); setReveal(false); }, [index]);
    const prev = () => { if (index > 0) setIndex(index - 1); };
    const next = () => { if (index < list.items.length - 1) setIndex(index + 1); };
    const applyMask = (r) => list.patch((y) => String(y.image_id) === String(x.image_id),
      () => ({ mask_qty: r.mask_qty, mask_regions: r.mask_regions, mask_source: r.mask_source, mask_at: r.mask_at }));
    const saveMask = async () => {
      setMbusy('save');
      try {
        const r = await post('/api/images/mask', { image_id: String(x.image_id), regions: edit });
        applyMask(r); setEdit(null);
        say.ok(r.mask_qty ? `已保存 ${r.mask_qty} 处打码` : '已标记为不用打码', '同一张图在别的景区下也一起改；之后自动检测不会覆盖');
      } catch (e) { say.err(e, '打码区没保存'); }
      setMbusy('');
    };
    const redetect = async () => {
      setMbusy('detect');
      try {
        const r = await post('/api/images/mask/detect', { image_id: String(x.image_id) });
        applyMask(r); setEdit(null);
        if (r.result === 'face') say.ok(`检测到 ${r.mask_qty} 张人脸`, '已记下打码区');
        else if (r.result === 'none') say.info('没检测到人脸', '有漏的可以点「编辑打码区」手动框');
        else say.warn('图片打不开', '链接可能已失效');
      } catch (e) { say.err(e, '检测失败'); }
      setMbusy('');
    };
    useEffect(() => {
      const f = (e) => {
        if (edit) { if (e.key === 'Escape') setEdit(null); return; }  // 编辑打码区时：Esc 退出编辑，不翻页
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
          : html`<div className=${'vimg' + (edit ? ' editing' : '')}><${MaskedImg} key=${x.record_id} fit="contain" src=${x.image_url} onError=${() => setBad(true)}
              regions=${edit || (x.mask_qty > 0 ? x.mask_regions : null)} reveal=${reveal} edit=${!!edit} onChange=${setEdit} /></div>`}
        ${edit && html`<div className="vtip"><${Ic.IconEdit} size="small" /> 在图上拖一个框添加打码区，点框右上角 × 删除 · Esc 退出</div>`}
        ${!edit && html`<button className="nav l" disabled=${index === 0} onClick=${prev} title="上一张 (←)"><${Ic.IconChevronLeft} /></button>
        <button className="nav r" disabled=${index >= list.items.length - 1} onClick=${next} title="下一张 (→)"><${Ic.IconChevronRight} /></button>`}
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
        <div className="sec">打码区 <${Help} position="left" note="图里的人脸记成打码区，页面上默认盖住" text=${['自动检测用本地模型，不调 AI；采到新图会自动检测（设置里可关）',
          '检测漏了、框错了：点「编辑打码区」手动拖框 / 删除，人工改过的不会被自动检测覆盖', '坐标按图片宽高归一化到 0~1000，交付时可导出打码区清单']} /></div>
        <div className=${'mask-box' + (x.mask_qty > 0 ? ' on' : '')}>
          ${edit ? html`<div>
              <div className="mask-st"><b>编辑中 · ${edit.length} 处</b></div>
              ${edit.length ? html`<div className="mask-list">${edit.map((r, i) => html`<div key=${i}>
                <span className="num">${i + 1}</span>
                <${Select} size="small" value=${r.type || '人脸'} style=${{ width: 92 }} optionList=${MASK_TYPES.map((t) => ({ value: t, label: t }))}
                  onChange=${(v) => setEdit(edit.map((y, k) => (k === i ? { ...y, type: v } : y)))} />
                <span className="muted sm">${r.src === 'auto' ? `自动 · ${r.score ?? ''}` : '人工'}</span>
                <span style=${{ flex: 1 }}></span>
                <${Button} size="small" theme="borderless" type="danger" icon=${html`<${Ic.IconDelete} />`} onClick=${() => setEdit(edit.filter((_, k) => k !== i))} /></div>`)}</div>`
                : html`<div className="muted sm" style=${{ margin: '6px 0' }}>没有打码区：保存后这张图记为「不用打码」</div>`}
              <div className="mask-act">
                <${Button} size="small" theme="solid" loading=${mbusy === 'save'} onClick=${saveMask}>保存<//>
                <${Button} size="small" onClick=${() => setEdit(null)}>取消<//>
                ${edit.length > 0 && html`<${Button} size="small" theme="borderless" type="tertiary" onClick=${() => setEdit([])}>全部清空<//>`}
              </div></div>`
            : html`<div>
              <div className="mask-st">${x.mask_qty > 0 ? html`<${Ic.IconEyeClosed} size="small" />` : ''}<b>${maskState(x)}</b></div>
              ${x.mask_at && html`<div className="muted sm">更新于 ${x.mask_at}</div>`}
              <div className="mask-act">
                <${Button} size="small" icon=${html`<${Ic.IconEdit} />`} disabled=${bad} onClick=${() => { setReveal(false); setEdit(x.mask_regions ? x.mask_regions.map((r) => ({ ...r })) : []); }}>编辑打码区<//>
                <${Button} size="small" icon=${html`<${Ic.IconScan} />`} loading=${mbusy === 'detect'} onClick=${redetect}>${x.mask_qty == null ? '检测人脸' : '重新检测'}<//>
                ${x.mask_qty > 0 && html`<${Button} size="small" theme="borderless" icon=${html`<${reveal ? Ic.IconEyeClosed : Ic.IconEyeOpened} />`}
                  onClick=${() => setReveal(!reveal)}>${reveal ? '盖住' : '看原图'}<//>`}
                ${x.mask_qty > 0 && html`<${Button} size="small" theme="borderless" icon=${html`<${Ic.IconDownload} />`}
                  onClick=${() => window.open(`/api/images/masked?image_id=${x.image_id}`, '_blank')}>打码后的图<//>`}
              </div></div>`}
        </div>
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
      api('/api/images/delivery/stats' + (q ? '?' + q : '')).then(setSt).catch((e) => say.err(e, '统计导出条数失败')).finally(() => setBusy(false));
    }, [q]);
    return html`<${Modal} title="导出图片数据（CSV）" visible onCancel=${onClose} footer=${null} width=${560}>
      <div className="form" style=${{ gridTemplateColumns: '84px minmax(0, 1fr)' }}>
        <${Field} label="范围"><${RadioGroup} type="button" value=${scope} onChange=${(e) => setScope(e.target.value)}>
          <${Radio} value="all">全部数据<//><${Radio} value="city" disabled=${!city}>${city ? `只要 ${city}` : '当前城市（未选）'}<//><//><//>
        <${Field} label="量级">${busy || !st ? html`<${Spin} size="small" />` : html`<span><b>${fmt(st.scenics)}</b> 个景区 · <b>${fmt(st.pois)}</b> 个 POI · <b>${fmt(st.images)}</b> 张图片
          ${st.dropped_unconfirmed ? html` <span className="muted sm">（另有 ${fmt(st.dropped_unconfirmed)} 张不导出）</span>` : ''}</span>`}<//>
        <${Field} label="内容" help=${['手册里的 19 个字段：record_id、poi_id、poi_name、scenic_id、scenic_name、image_url、lon、lat、province、city、district、total_count、review_id、image_id、width、height、collect_time、data_source、is_modified（不含分区字段 travel_date）',
          '只含已审核景区当前保留的 POI 的图片；景区还没审核、或 POI 已取消保留的不导出', '真实数据不截断，按景区、POI 排序；Excel 直接打开']}><span className="sm">19 个字段 · 已审核景区保留的 POI</span><//>
        <${Field} label="打码区" help=${['交付文件只有图片链接（原图），人脸打码区另附一份清单', '一行一张有打码区的图，按 record_id 和交付文件对应', 'mask_regions 的 bbox 按图片宽高归一化到 0~1000，左上角为原点', '打码后的图片可在图片库大图里单张下载']}>
          <a className="sm" href=${'/api/images/masks.jsonl' + (q ? '?' + q : '')} onClick=${() => say.info('开始下载打码区清单')}>下载打码区清单（JSONL）</a><//>
      </div>
      <div style=${{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 18 }}>
        <${Button} onClick=${onClose}>取消<//>
        <a className="semi-button semi-button-primary semi-button-solid" style=${{ padding: '0 16px', height: 32, display: 'inline-flex', alignItems: 'center', gap: 6, borderRadius: 6, color: '#fff', textDecoration: 'none',
            pointerEvents: st && st.images ? 'auto' : 'none', opacity: st && st.images ? 1 : 0.5 }}
          href=${'/api/images/delivery?fmt=csv' + (q ? '&' + q : '')} onClick=${() => { say.info('开始下载', '数据多时浏览器会持续下载一会儿，别关页面'); onClose(); }}><${Ic.IconDownload} />下载 CSV<//a>
      </div>
    <//>`;
  }

  const MASK_OPTS = [{ value: '', label: '全部图片' }, { value: 'face', label: '有打码区' }, { value: 'none', label: '没有人脸' }, { value: 'todo', label: '还没检测' },
    { value: 'manual', label: '人工改过' }, { value: 'bad', label: '打不开' }];

  /** 人脸打码：批量检测（当前筛选 / 全部），看进度和日志 */
  function FaceModal({ f, scopeName, onClose, onDone }) {
    const [d, reload] = usePoll(() => api('/api/faces'), 1500);
    const [scope, setScope] = useState(f.city || f.scenic_id || f.poi_id || f.q ? 'cur' : 'all');
    const [redo, setRedo] = useState(false);
    const [busy, setBusy] = useState(false);
    const running = d && d.status === 'running';
    const was = useRef(false);
    useEffect(() => { if (was.current && d && !running) onDone(); was.current = !!running; }, [d && d.status]); // eslint-disable-line
    const start = async () => {
      setBusy(true);
      try {
        await post('/api/faces/start', { ...(scope === 'cur' ? { city: f.city, scenic_id: f.scenic_id, poi_id: f.poi_id, q: f.q, scope_name: scopeName } : {}), redo });
        say.ok('开始检测人脸', '在这里看进度，关掉窗口也会继续'); reload();
      } catch (e) { say.err(e, '没开始检测'); }
      setBusy(false);
    };
    const stop = async () => { try { await post('/api/faces/stop', {}); reload(); } catch (e) { say.err(e, '停止失败'); } };
    const st = (d && d.stats) || {};
    return html`<${Modal} title=${ttl('人脸打码', ['每张图下载一次，用本地模型找人脸，不调 AI、不花钱', '只给真人的脸打码：佛像、石像、蜡像、雕塑、壁画这些本地模型判断不是真人，不打码（拿不准的照样打码）', '栏杆、花草、玻璃反光这类远看像脸的纹理：放大复检找不到脸的，不打码',
      '记下打码区（人脸外扩一圈），页面上默认盖住；交付可导出打码区清单',
      `采到的新图${d && d.auto ? '每分钟自动检测一次' : '不会自动检测'}，在「设置 → 图片采集」里改`])} visible onCancel=${onClose} width=${620}
        footer=${html`<${Button} onClick=${onClose}>关闭<//>${running ? html`<${Button} type="danger" onClick=${stop}>停止<//>`
          : html`<${Button} theme="solid" loading=${busy} disabled=${!d || !d.available} onClick=${start}>开始检测<//>`}`}>
      ${!d ? html`<${Spin} />` : html`<div>
        ${!d.available && html`<${Notice} type="warning" title="人脸检测用不了" style=${{ marginBottom: 12 }}>${d.unavailable_reason}<//>`}
        ${d.available && !d.real_check && html`<${Notice} type="info" title="真人判断还没就绪：检测到的脸都会打码（佛像、雕像也会打）" style=${{ marginBottom: 12 }}>
          ${d.real_reason}；开始检测时会自动下载，下载不了可在服务器上运行 <code>python run.py faces --get-model</code><//>`}
        <div className="face-stats">
          <div><b>${fmt(st.total)}</b><span>张图</span></div>
          <div className="on"><b>${fmt(st.face)}</b><span>有打码区（共 ${fmt(st.regions)} 处）</span></div>
          <div><b>${fmt(st.none)}</b><span>没有人脸</span></div>
          <div className=${st.todo ? 'todo' : ''}><b>${fmt(st.todo)}</b><span>还没检测</span></div>
        </div>
        ${running ? html`<div style=${{ marginTop: 14 }}>
            <div className="sm" style=${{ display: 'flex', gap: 8, alignItems: 'center' }}><${Spin} size="small" />
              <b>${d.kind === 'auto' ? '自动检测新图' : '检测中'} · ${d.scope}</b><span className="grow" style=${{ flex: 1 }}></span>
              <span className="num">${fmt(d.done)} / ${fmt(d.total)}</span></div>
            <${Progress} percent=${pct(d.done, d.total)} showInfo=${false} size="small" style=${{ margin: '8px 0' }} />
            <div className="muted sm">有人脸 ${fmt(d.face)} · 没有 ${fmt(d.none)}${d.statue ? ` · 不是真人的脸没打码 ${fmt(d.statue)} 处` : ''}${d.bad ? ` · 打不开 ${fmt(d.bad)}` : ''}${d.fail ? ` · 没下载到 ${fmt(d.fail)}` : ''}</div></div>`
          : html`<div className="form" style=${{ gridTemplateColumns: '72px minmax(0, 1fr)', marginTop: 16 }}>
            <${Field} label="范围"><${RadioGroup} type="button" value=${scope} onChange=${(e) => setScope(e.target.value)}>
              <${Radio} value="cur" disabled=${!(f.city || f.scenic_id || f.poi_id || f.q)}>${scopeName ? `当前筛选：${scopeName}` : '当前筛选（未筛选）'}<//><${Radio} value="all">全部<//><//><//>
            <${Field} label="检测"><${Checkbox} checked=${redo} onChange=${(e) => setRedo(!!e.target.checked)}>已检测过的也重新检测
              <${Help} text="人工改过打码区的图不动" /><//><//>
          </div>`}
        ${d.message && !running && html`<${Notice} type=${d.status === 'error' ? 'danger' : 'success'} title=${d.status === 'error' ? '上次检测出错' : '上次检测'} style=${{ marginTop: 14 }}>${d.message}<//>`}
        ${(d.log || []).length > 0 && html`<${LogBox} lines=${d.log} live=${running} title="人脸打码" style=${{ height: 180, marginTop: 14 }} />`}
      </div>`}
    <//>`;
  }

  function GalleryPage({ query }) {
    const init = () => ({ city: query.city || '', scenic_id: query.scenic_id || '', poi_id: query.poi_id || '', score_min: query.score_min || '',
      sort: query.sort || 'collect', q: query.q || '', mask: query.mask || '' });
    const [f, setF] = useState(init);
    useEffect(() => { setF(init()); }, [query.city, query.scenic_id, query.poi_id, query.q, query.mask]); // eslint-disable-line
    const [scq, setScq] = useState('');
    const deb = useRef(null);
    const onScenicSearch = (v) => { clearTimeout(deb.current); deb.current = setTimeout(() => setScq(v || ''), 250); };
    const [fac] = usePoll(() => api(`/api/image_facets?${qs({ city: f.city, scenic_id: f.scenic_id, q: scq })}`), 0, [f.city, f.scenic_id, scq]);
    const facets = fac || { scenics: [], pois: [], cities: [] };
    const list = useInfinite('/api/images', f, 60);
    // 后台在检测人脸（新采的图自动检测）：每 8 秒查一下还没检测的小图，检测完的直接补上打码，不用重开页面
    const listRef = useRef(list); listRef.current = list;
    useEffect(() => {
      const t = setInterval(async () => {
        if (document.hidden) return;
        const ids = [...new Set(listRef.current.items.filter((y) => y.mask_qty == null).map((y) => String(y.image_id)))].slice(0, 500);
        if (!ids.length) return;
        try {
          const m = await post('/api/images/masks', { image_ids: ids });
          if (Object.values(m).some((v) => v.mask_qty != null)) listRef.current.patch((y) => m[y.image_id] && m[y.image_id].mask_qty != null, (y) => m[y.image_id]);
        } catch (e) { /* 下次再试 */ }
      }, 8000);
      return () => clearInterval(t);
    }, []);
    const box = useRef(null); const sentinel = useRef(null);
    const [vi, setVi] = useState(-1);
    const [expOpen, setExpOpen] = useState(false);
    const [faceOpen, setFaceOpen] = useState(false);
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
      confirmBox({
        title: `删除 ${fmt(ids.length)} 张图片`, danger: true, okText: '删除',
        points: [['del', html`从图片库删除，交付表 <code>ods_prd_poi_image_di</code> 同步删除，不可恢复`],
          ['keep', '记进已删除名单，以后重新采集同一景区也不会写回'],
          ['info', '已经用这些图做的 AI 标注不受影响；要一起删，去「AI 标注 → 标注结果」']],
        onOk: async () => {
          try {
            const r = await post('/api/images/delete', { record_ids: ids });
            const gone = new Set(ids);
            list.remove((x) => gone.has(x.record_id));
            say.ok(`已删除 ${fmt(r.deleted)} 张图片`, `交付表同步删了 ${fmt(r.ods_deleted)} 行；之后重采不会写回`);
            if (after) after();
          } catch (e) { say.err(e, '删除失败'); }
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
    const filtered = f.city || f.scenic_id || f.poi_id || f.score_min || f.q || f.mask || f.sort !== 'collect';
    const scLabel = (scenicOpts.find((o) => o.value === f.scenic_id) || {}).label;
    const scopeName = [f.city && shortCity(f.city), f.scenic_id && (scLabel || f.scenic_id).split(' · ')[0],
      f.poi_id && ((poiOpts.find((o) => o.value === f.poi_id) || {}).label || '').split(' · ')[0], f.q].filter(Boolean).join(' · ');
    return html`<div className="page">
      <${HeadExtra}><span className="toolbar" style=${{ flex: 1, justifyContent: 'flex-end' }}>
          ${list.total != null && html`<span className="sub" style=${{ marginRight: 'auto' }}>共 ${fmt(list.total)} 张</span>`}
          <${Select} value=${f.city} onChange=${(v) => set({ city: v || '', scenic_id: '', poi_id: '' })} optionList=${cityOpts} style=${{ width: 120 }} />
          <${Select} value=${f.scenic_id || undefined} placeholder="全部景区（可搜索）" optionList=${scenicOpts} style=${{ width: 180 }} filter remote
            onSearch=${onScenicSearch} showClear onChange=${(v) => set({ scenic_id: v || '', poi_id: '' })} emptyContent="没有有图片的景区" />
          <${Select} value=${f.poi_id || undefined} placeholder=${f.scenic_id ? '全部 POI' : '先选景区'} disabled=${!f.scenic_id} optionList=${poiOpts}
            style=${{ width: 150 }} showClear onChange=${(v) => set({ poi_id: v || '' })} />
          <${Select} value=${f.score_min} onChange=${(v) => set({ score_min: v })} optionList=${SCORE_OPTS} style=${{ width: 110 }} />
          <${Select} value=${f.mask} onChange=${(v) => set({ mask: v })} optionList=${MASK_OPTS} style=${{ width: 110 }} />
          <${Select} value=${f.sort} onChange=${(v) => set({ sort: v })} optionList=${SORT_OPTS} style=${{ width: 130 }}
            prefix=${html`<${Ic.IconSort} style=${{ marginLeft: 8, color: 'var(--ink-3)' }} />`} />
          ${filtered && html`<${Button} theme="borderless" type="tertiary" onClick=${() => { setF({ city: '', scenic_id: '', poi_id: '', score_min: '', sort: 'collect', q: '', mask: '' }); go('gallery'); }}>重置<//>`}
          <span className="tb-sep"></span>
          ${selMode ? html`<span className="sel-bar">
              <b>已选 ${fmt(sel.size)} 张</b>
              <${Button} size="small" theme="borderless" onClick=${() => setSel(new Set(list.items.map((x) => x.record_id)))}>全选已加载（${fmt(list.items.length)}）<//>
              <${Button} size="small" theme="borderless" type="tertiary" onClick=${exitSel}>取消（Esc）<//>
              <${Button} size="small" type="danger" theme="solid" icon=${html`<${Ic.IconDelete} />`} disabled=${!sel.size}
                onClick=${() => doDelete([...sel], exitSel)}>删除${sel.size ? `（${fmt(sel.size)}）` : ''}<//>
            </span>`
            : html`<span className="gal-act"><${Button} icon=${html`<${Ic.IconCheckboxTick} />`} title="选择" onClick=${() => setSelMode(true)} disabled=${!list.items.length}>选择<//>
              <${Button} icon=${html`<${Ic.IconEyeClosed} />`} title="人脸打码" onClick=${() => setFaceOpen(true)}>人脸打码<//></span>
              <${Button} theme="solid" icon=${html`<${Ic.IconDownload} />`} onClick=${() => setExpOpen(true)}>导出 CSV<//>`}
        </span><//>
      <${Card} className="fill" bodyClass="flush">
        <div className="gallery" ref=${box}>
          ${list.items.length ? html`<div className="grid">${list.items.map((x, i) => html`<${Thumb} key=${x.record_id} x=${x} onOpen=${() => setVi(i)}
              selecting=${selMode} selected=${sel.has(x.record_id)} onToggle=${(e) => toggle(i, e)} />`)}</div>`
            : !list.loading && html`<${Empty} description=${list.error || '没有符合条件的图片'} style=${{ padding: 60 }} />`}
          <div ref=${sentinel} className="more">${listFoot(list, '张')}</div>
        </div>
      <//>
      ${expOpen && html`<${ImageExport} city=${f.city} onClose=${() => setExpOpen(false)} />`}
      ${faceOpen && html`<${FaceModal} f=${f} scopeName=${scopeName} onClose=${() => setFaceOpen(false)} onDone=${() => list.reload()} />`}
      ${vi >= 0 && html`<${Viewer} list=${list} index=${vi} setIndex=${setVi} onClose=${() => setVi(-1)}
        onDelete=${(ids) => doDelete(ids, () => { if (vi >= list.items.length - 1) setVi(Math.max(-1, list.items.length - 2)); })} />`}
    </div>`;
  }

  // ------------------------------------------------------------ 客服数据（大模型改写原始客服问答 → 在线客服会话）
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
  const GD_KB = [['guide', '景区讲解包'], ['redqa', 'RedAttractionQA'], ['scenic', '景区表基础资料'], ['ctrip', '携程景区介绍']].map(([value, label]) => ({ value, label }));
  const CS_GRADES = ['5A', '4A', '3A', '2A', '1A'].map((x) => ({ value: x, label: x }));
  const ymd = (d) => (d ? `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}` : '');
  const CS_KIND = { ok: ['green', '成功'], skipped: ['grey', '跳过·非本景区'], rejected: ['orange', '不合格'], failed: ['red', '调用失败'], cancelled: ['grey', '未处理'] };

  function Bubble({ t }) {
    const user = t.role === 'user' || t.role === '游客';
    return html`<div className=${'bubble ' + (user ? 'u' : 'a')}>
      <div className="meta">${user ? '游客' : (t.agent_id === 'ROBOT' ? '机器人' : t.agent_id ? `客服 ${t.agent_id}` : (t.role || '客服'))}${t.ts ? ' · ' + t.ts : ''}${t.msg_type === 'card' ? ' · 卡片' : ''}</div>
      <div className=${'txt' + (t.msg_type === 'card' ? ' card' : '')}>${t.text}</div></div>`;
  }

  /** 一条生成结果（客服会话 / 讲解评价 / 个性化讲解）：「处理记录」的数据交换和「标注结果」共用 */
  function RecordView({ rec }) {
    const src = rec.source || {};
    const flags = src.check_flags || [];
    const review = src.needs_review && html`<${Notice} type="warning" title="这条需复核" style=${{ marginBottom: 8 }}>${flags.length ? html`<${Points} items=${flags.map((x) => ['warn', x])} style=${{ gap: 4, marginTop: 4 }} />` : '质检未通过'}<//>`;
    const json = (what) => html`<details style=${{ marginTop: 8 }}><summary className="muted">完整 JSON（${what}）</summary><pre className="log" style=${{ maxHeight: 320 }}>${JSON.stringify(rec, null, 2)}</pre></details>`;
    const list = (x, sep = '、') => (x || []).join(sep) || '—';
    if (rec.eval_result) {
      const er = rec.eval_result, sc = er.scores, clip = rec.guide_clip || { asr_text: rec.guide_clip_txt }, dis = er.disfluency || {};
      return html`<div>${review}
        <div className="muted sm" style=${{ margin: '0 0 4px 2px' }}>guide_clip${clip.source ? ` · ${clip.source}` : ''}${clip.duration_sec != null ? ` · ${clip.duration_sec} 秒` : ''}${clip.asr_confidence != null ? ` · 置信度 ${clip.asr_confidence}` : ''}${clip.collect_time ? ` · 采集 ${clip.collect_time}` : ''}（合成文字）</div>
        <div className="gd-txt">${clip.asr_text || '—'}</div>
        <div className="muted sm" style=${{ margin: '10px 0 4px 2px' }}>标准答案 <${Help} text="eval_result：交付时在溯源 sidecar 里，不给标注员" /></div>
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

  /** 自检修复任务的一条：没有原始资料 / 提示词，显示修了什么 + 修后的样本 */
  function FixItemView({ rec, ex }) {
    if (!rec) return html`<${Notice} title="这一条没有结果" err="没有返回修复后的样本" />`;
    const g = rec.source || {}, sf = g.self_fix, cot = ex.cot || {};
    const list = (title, xs) => (xs && xs.length ? html`<div style=${{ marginTop: 8 }}><div className="muted sm">${title}</div>
      <ul className="sm" style=${{ margin: '4px 0 0', paddingLeft: 18 }}>${xs.map((x, i) => html`<li key=${i}>${typeof x === 'string' ? x : JSON.stringify(x)}</li>`)}</ul></div>` : '');
    const st = { ok: '通过', review: '需复核', failed: '失败' };
    return html`<div className="xchg">
      <div className="col">
        <h4>① 样本自检自修 <span className="muted">${sf ? (sf.status === 'fixed' ? '修好了' : '修后仍需复核') : '这一轮没改样本'}</span></h4>
        ${sf ? html`${list('修之前的问题', sf.before)}${list('改了什么', sf.actions)}${list('模型自查出的问题', sf.self_check)}
          ${(g.check_flags || []).length ? list('仍没过的检查', g.check_flags) : ''}` : html`<div className="muted sm">只重写了思维链</div>`}
        <h4 style=${{ marginTop: 14 }}>② 思维链 <span className="muted">${st[cot.status] || cot.status || '没有重写'}${cot.attempts > 1 ? ` · 模型自修 ${cot.attempts - 1} 次` : ''}</span></h4>
        ${list('程序改对', cot.fixed)}${list('仍没过的校验', cot.problems)}
        ${cot.status === 'ok' && !(cot.fixed || []).length ? html`<div className="muted sm">按当前口径重写后通过</div>` : ''}
      </div>
      <div className="col" style=${{ flex: 2 }}>
        <h4>③ 修复后的样本 <span className="muted">${rec.session_id || rec.eval_task_id || rec.request_id || ''}</span></h4>
        <${RecordView} rec=${rec} />
      </div>
    </div>`;
  }

  function CsItemSheet({ jobId, n, onClose, url }) {
    const [d, setD] = useState(null);
    useEffect(() => { setD(null); if (n) api(url ? `${url}/${n}` : `/api/cs/item/${jobId}/${n}`).then(setD).catch((e) => setD({ error: e.message })); }, [jobId, n, url]);
    const rec = d && d.record, src = d && d.source, ex = (d && d.exchange) || {};
    const expand = src && (src.mode === 'expand' || (src.mode || '').startsWith('guide_'));
    return html`<${SideSheet} visible=${!!n} onCancel=${onClose} closeOnEsc width=${1100}
      title=${d && src ? (expand ? `数据交换 · ${src.scenic_name} · ${src.topic_name} 第 ${d.variant} 版` : `数据交换 · ${src.dialogue_id} 第 ${d.variant} 版`) : d && rec ? `自检修复 · ${rec.session_id || rec.eval_task_id || rec.request_id || ''}` : '数据交换'}>
      ${!d ? html`<${Spin} />` : d.error && !src ? html`<${Notice} title="读不到这一条的数据交换" err=${d.error} />`
        : !src ? html`<${FixItemView} rec=${rec} ex=${ex} />` : html`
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
            : d.kind === 'skipped' ? html`<${Notice} type="info" title="跳过：原对话问的不是这个景区">
                <div>${d.error}</div>
                <${Points} style=${{ marginTop: 8, gap: 6 }} items=${[['info', '只按真实问答改写；换成本景区的问题就得编答案，所以不生成'], ['keep', '不算不合格，再次开始也不会重复调用模型']]} /><//>`
            : html`<${Notice} title="这一条没有生成结果" err=${d.error || '模型没有返回可用内容'} />`}
        </div>
      </div>`}
    <//>`;
  }


  // ------------------------------------------------------------ 任务中心
  /** 批量自动审核（任务中心「新建」）：规则判得了的直接通过，判不了的交给 AI */
  function AutoReviewModal({ visible, cities, onClose, onSubmitted }) {
    const [ar, setAr] = useState({ city: '', grade: '', q: '', limit: 0, spots: false, cache_only: false, dry_run: false, use_ai: true });
    const [busy, setBusy] = useState(false);
    if (!visible) return null;
    const sa = (k) => (v) => setAr((o) => ({ ...o, [k]: v }));
    const submit = async () => {
      setBusy(true);
      try { const j = await post('/api/jobs', { type: 'auto_review', params: ar }); say.ok(`批量自动审核 #${j.id} 已提交`, '在「任务中心」看进度'); onSubmitted(j); onClose(); } catch (e) { say.err(e, '提交失败'); }
      setBusy(false);
    };
    return html`<${Modal} title=${ttl('批量自动审核', ['名称一致、且地址相近 / 门牌一致 / 同省市区的，直接通过', '规则判不了的交给 AI：有把握的也通过，之后在核对页筛「AI 通过（待复核）」人工复核', '拿不准的留给人工；通过的自动排进图片采集'])} visible=${true} onCancel=${onClose} width=${640}
        footer=${html`<${Button} onClick=${onClose}>取消<//><${Button} theme="solid" icon=${html`<${Ic.IconPlay} />`} loading=${busy} onClick=${submit}>开始<//>`}>
      <div className="form" style=${{ gridTemplateColumns: '72px minmax(0, 1fr)' }}>
        <${Field} label="范围">
          <${CitySelect} value=${ar.city} onChange=${sa('city')} cities=${cities} style=${{ width: 130 }} />
          <${Input} value=${ar.grade} onChange=${sa('grade')} placeholder="等级，如 5A,4A" style=${{ width: 140 }} showClear />
          <${Input} value=${ar.q} onChange=${sa('q')} placeholder="景区名 / ID" style=${{ width: 160 }} showClear />
        <//>
        <${Field} label="数量" help="0 = 不限"><span className="lbl">最多</span><${InputNumber} hideButtons value=${ar.limit} onChange=${sa('limit')} min=${0} style=${{ width: 110 }} suffix="个景区" /><//>
        <${Field} label="选项">
          <${Checkbox} checked=${ar.use_ai} onChange=${(e) => sa('use_ai')(e.target.checked)}>规则判不了的交给 AI <${Help} text="需要先在「设置 → AI 判断」里开启并填 API Key" /><//>
          <${Checkbox} checked=${ar.spots} onChange=${(e) => sa('spots')(e.target.checked)}>再搜核心景点 <${Help} text="景区名搜不到合适 POI 时，再用核心景点名去搜一遍" /><//>
          <${Checkbox} checked=${ar.cache_only} onChange=${(e) => sa('cache_only')(e.target.checked)}>只用缓存 <${Help} text="只用之前搜过的结果，不再打开携程搜索，快但可能漏" /><//>
          <${Checkbox} checked=${ar.dry_run} onChange=${(e) => sa('dry_run')(e.target.checked)}>试运行 <${Help} text="只在日志里看会怎么判，不写库" /><//>
        <//>
      </div>
    <//>`;
  }

  /** 采集 / 审核任务：任务表 + 选中任务的日志 */
  function CrawlJobs({ jobs, refresh, sel, setSel }) {
    const selId = sel || (jobs && jobs[0] && jobs[0].id);
    const [detail] = usePoll(() => (selId ? api(`/api/jobs/${selId}?tail=500`) : null), 2000, [selId]);
    const cancel = async (id) => { try { await post(`/api/jobs/${id}/cancel`); say.info(`任务 #${id} 正在取消`, '当前这一个处理完就停'); refresh(); } catch (e) { say.err(e, '取消失败'); } };
    const cols = [
      { title: '#', dataIndex: 'id', width: 70, sorter: (a, b) => (Number(a.id) || 0) - (Number(b.id) || 0), },
      { title: '类型', dataIndex: 'type_name', width: 110, render: (v) => html`<span className="nw">${v}</span>` },
      { title: '状态', dataIndex: 'status', width: 90, render: jobTag },
      { title: '进度', dataIndex: 'done', width: 160, render: (v, r) => html`<div style=${{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <${Progress} percent=${r.total ? pct(v, r.total) : r.status === 'done' ? 100 : 0} showInfo=${false} size="small" style=${{ flex: 1, margin: 0 }} />
          <span className="nw muted">${v}/${r.total || '?'}</span></div>` },
      { title: '开始', dataIndex: 'started', width: 110, render: (v, r) => html`<span className="nw">${(v || r.created || '').slice(5, 16)}</span>` },
      { title: '最新', dataIndex: 'last', render: (v) => html`<div className="ell muted sm" title=${v || ''}>${(v || '').slice(9)}</div>` },
      { title: '', dataIndex: 'op', width: 70, render: (v, r) => (['queued', 'running'].includes(r.status)
        ? html`<${Button} size="small" type="danger" theme="borderless" onClick=${(e) => { e.stopPropagation(); cancel(r.id); }}>取消<//>` : null) },
    ];
    const box = useRef(null); const h = useHeight(box);
    return html`<div className="row2 fill" style=${{ gridTemplateColumns: 'minmax(0, 1.25fr) minmax(0, 1fr)' }}>
      <${Card} title="采集 / 审核任务" sub=${jobs ? `共 ${jobs.length} 个` : ''} note="按提交顺序逐个执行" bodyClass="flush"
          help=${['批量自动审核、批量采集图片都在这里排队', '遇到携程登录 / 验证会停在「需要人工」，处理完自动继续']}>
        <div className="fill" ref=${box}>${h > 0 && html`<${Table} size="middle" columns=${cols} dataSource=${jobs || []} rowKey="id" pagination=${false}
          scroll=${{ y: h - 41 }} loading=${!jobs} empty=${html`<${Empty} description="还没有任务：右上角「批量自动审核」，或到「图片采集」页批量采集" />`}
          onRow=${(r) => ({ onClick: () => setSel(r.id), style: { cursor: 'pointer', background: r.id === selId ? 'var(--semi-color-primary-light-default)' : undefined } })} />`}</div>
      <//>
      <div style=${{ minHeight: 0, display: 'flex', flexDirection: 'column', gap: 10 }}>
        ${detail && detail.type === 'images' && detail.status === 'running' && html`<div className="card" style=${{ flex: 'none', padding: 12 }}><${CrawlNowForJob} jobId=${detail.id} /></div>`}
        <${LogBox} lines=${detail && detail.log} live=${!!detail && ['running', 'queued'].includes(detail.status)} title=${detail ? `#${detail.id} ${detail.type_name} 日志` : '日志（点左边一行看）'} style=${{ flex: 1, minHeight: 0 }} />
      </div>
    </div>`;
  }

  /** 任务中心：所有后台任务集中看——采集 / 审核、AI 标注、迁移 / 补表 */
  function JobsPage({ query, cities }) {
    const tab = ['label', 'dm'].includes(query.tab) ? query.tab : 'crawl';
    const [jobs, refresh] = usePoll(() => api('/api/jobs'), 2500);
    const [lt] = usePoll(() => api('/api/lt/tasks?limit=200'), 4000);
    const [dmj] = usePoll(() => api('/api/dm/migrations'), 4000);
    const [sel, setSel] = useState(query.id ? Number(query.id) : null);
    const [ar, setAr] = useState(false);
    const live = (xs, k = 'status') => (xs || []).filter((x) => ['running', 'queued'].includes(x[k])).length;
    const count = (n, run) => html` <span className="muted num">${n}</span>${run ? html`<span className="run-dot" title=${`${run} 个进行中`}></span>` : ''}`;
    const ltItems = (lt && lt.items) || [];
    const dmItems = (dmj && dmj.items) || [];
    return html`<div className="page">
      <${HeadExtra}>
        <${RadioGroup} type="button" value=${tab} onChange=${(e) => go('jobs', e.target.value === 'crawl' ? {} : { tab: e.target.value })}>
          <${Radio} value="crawl">采集 / 审核${count((jobs || []).length, live(jobs))}<//>
          <${Radio} value="label">AI 标注${count(lt ? lt.total : 0, live(ltItems))}<//>
          <${Radio} value="dm">迁移 / 补表${count(dmItems.length, live(dmItems))}<//>
        <//>
        <span className="grow" style=${{ flex: 1 }}></span>
        ${tab === 'crawl' && html`<${Button} icon=${html`<${Ic.IconTickCircle} />`} onClick=${() => setAr(true)}>批量自动审核<//>
          <${Button} icon=${html`<${Ic.IconCamera} />`} onClick=${() => go('images')}>到「图片采集」批量采集<//>`}
        ${tab === 'label' && html`<${Button} icon=${html`<${Ic.IconPlus} />`} onClick=${() => go('label')}>到「AI 标注」新建<//>`}
        ${tab === 'dm' && html`<${Button} icon=${html`<${Ic.IconServer} />`} onClick=${() => go('dmap')}>到「数据地图」迁移 / 补表<//>`}
      <//>
      ${tab === 'crawl' ? html`<${CrawlJobs} jobs=${jobs} refresh=${refresh} sel=${sel} setSel=${setSel} />`
        : tab === 'label' ? html`<${LtTaskList} ds="" onOpen=${(id, r) => go('label', { ds: r.dataset, task: id })} />`
          : html`<${MigrationsCard} empty="还没有迁移 / 补表任务：到「数据地图」勾选表点「迁移选中」，或点「补齐缺的表」" />`}
      <${AutoReviewModal} visible=${ar} cities=${cities} onClose=${() => setAr(false)} onSubmitted=${(j) => { setSel(j.id); refresh(); }} />
    </div>`;
  }

  function CrawlNowForJob({ jobId }) {
    const [d, refresh] = usePoll(() => api('/api/crawl'), 2000);
    const a = ((d && d.active) || []).filter((x) => x.source === 'job' && x.job_id === jobId);
    return html`<${CrawlNow} active=${a} refresh=${refresh} empty="正在切换 POI…" />`;
  }

  // ------------------------------------------------------------ 设置
  /** AI 调用记录：每次调用的结果 / 失败原因 / 用时 / request id；完整日志在 logs/ai_calls.jsonl */
  function AILog({ style }) {
    const [d, refresh] = usePoll(() => api('/api/ai/log?limit=200'), 5000);
    const [cur, setCur] = useState(null);
    const box = useRef(null); const h = useHeight(box);
    const items = (d && d.items) || [];
    const cols = [
      { title: '时间', dataIndex: 'time', width: 120, render: (v) => html`<span className="num nw sm">${(v || '').slice(5)}</span>` },
      { title: '景区', dataIndex: 'scenic_name', width: 200, render: (v, r) => html`<div className="cell-2"><div className="t ell">${v || r.scenic_id || '—'}</div>
          <div className="d">${r.model || ''}${r.thinking ? ' · 思考' : ''}${r.web_search ? ' · 联网' : ''}${r.items != null ? ` · ${r.items} 个候选` : ''}</div></div>` },
      { title: '结果', dataIndex: 'ok', width: 84, render: (v) => (v ? stTag('green', '成功') : stTag('red', '失败')) },
      { title: '用时', dataIndex: 'elapsed', width: 84, align: 'right', sorter: (a, b) => (Number(a.elapsed) || 0) - (Number(b.elapsed) || 0), render: (v) => html`<span className="num sm">${v != null ? v + 's' : '—'}</span>` },
      { title: '说明', dataIndex: 'error', render: (v, r) => html`<div className=${'ell sm ' + (r.ok ? 'muted' : '')} style=${{ color: r.ok ? undefined : '#c62828' }}
          title=${v || r.summary || ''}>${r.ok ? `${r.approve ? '可通过' : '拿不准'} · 置信度 ${Number(r.confidence || 0).toFixed(2)} · ${r.summary || r.raw || ''}` : v}</div>` },
    ];
    return html`<${Card} title="AI 调用记录" sub=${items.length ? `最近 ${items.length} 次` : ''} className=${style ? '' : 'fill'} style=${style} bodyClass="flush"
        note="每次调用 AI 都记一笔，点一行看详情"
        help=${['记成功 / 失败原因、用时、request_id、返回片段', html`完整日志在 <code>${(d && d.file) || 'logs/ai_calls.jsonl'}</code>`]}
        extra=${html`<${Button} size="small" icon=${html`<${Ic.IconRefresh} />`} onClick=${refresh} />`}>
      <div className="fill" ref=${box} style=${{ minHeight: 160 }}>${h > 0 && html`<${Table} size="middle" columns=${cols} dataSource=${items}
        rowKey=${(r) => (r.time || '') + (r.scenic_id || '') + (r.elapsed || '')} pagination=${false} scroll=${{ y: h - 41 }}
        onRow=${(r) => ({ onClick: () => setCur(r), style: { cursor: 'pointer' } })} empty=${html`<${Empty} description="还没有调用过 AI" />`} />`}</div>
      <${Modal} title=${cur ? `AI 调用 · ${cur.scenic_name || cur.scenic_id || ''}` : 'AI 调用'} visible=${!!cur} onCancel=${() => setCur(null)} footer=${null} width=${720}>
        ${cur && html`<div>
          ${cur.ok ? html`<${Notice} type=${cur.approve ? 'success' : 'info'} title=${`${cur.approve ? '可以通过' : '拿不准，留给人工'} · 置信度 ${Number(cur.confidence || 0).toFixed(2)}`}>${cur.summary || cur.raw || ''}<//>`
            : html`<${Notice} title="调用失败" err=${cur.error || '没有返回'} />`}
          <${Points} style=${{ margin: '14px 0', gap: 6 }} items=${[
            ['time', html`${cur.time || ''} · 用时 <b>${cur.elapsed != null ? cur.elapsed + ' 秒' : '—'}</b>`],
            ['info', html`模型 <b>${cur.model || '—'}</b>${cur.thinking ? ' · 深度思考' : ''}${cur.web_search ? ' · 联网搜索' : ''}${cur.items != null ? ` · ${cur.items} 个候选` : ''}`],
            cur.request_id ? ['link', html`request_id <code>${cur.request_id}</code>（找火山方舟排查用）`] : null]} />
          <details className="raw"><summary>完整记录（JSON）</summary><pre className="log" style=${{ maxHeight: 360 }}>${JSON.stringify(cur, null, 2)}</pre></details>
        </div>`}
      <//>
    <//>`;
  }

  /** 服务用的浏览器：是什么、运行多久、下次定时重建；可立即重启 */
  function BrowserCard({ st, set }) {
    const [b, refresh] = usePoll(() => api('/api/browser'), 3000);
    const dur = (sec) => (sec == null ? '—' : sec >= 3600 ? `${Math.floor(sec / 3600)} 小时 ${Math.floor((sec % 3600) / 60)} 分` : `${Math.floor(sec / 60)} 分 ${Math.floor(sec % 60)} 秒`);
    const restart = async () => { try { const r = await post('/api/browser/restart'); say.info('浏览器重建中', r.message); refresh(); } catch (e) { say.err(e, '重建浏览器失败'); } };
    const ua = (b && b.user_agent) || '';
    const ver = (ua.match(/(Chrome|Edg|HeadlessChrome)\/([\d.]+)/) || [])[0] || '';
    return html`<${Card} title="浏览器" sub=${b ? (b.restarting ? '重建中…' : b.running ? '运行中' : '未启动') : ''} style=${{ flex: 'none' }}
        note="服务自己开的浏览器，核对搜索、采集、批量任务各用一个标签页"
        help=${['重建 = 关掉整个浏览器，下次用到时重新启动', '携程登录状态会保留', '会先等正在搜 / 正在采的那个 POI 做完（最多 5 分钟）']}
        extra=${html`<${Button} size="small" icon=${html`<${Ic.IconRefresh} />`} loading=${b && b.restarting} onClick=${restart}>立即重启<//>`}>
      ${b && html`<div className="kv sm">
        <span>类型</span><div>${b.kind}${b.headless ? '（无界面）' : ''}${ver ? ` · ${ver}` : ''}</div>
        <span>用户目录</span><div className="ell" title=${b.profile}>${b.profile}</div>
        <span>运行</span><div>${b.running ? `已运行 ${dur(b.now - b.started_at)} · ${b.tabs} 个标签页 · ${b.in_use ? `${b.in_use} 个操作在用` : '空闲'}` : '未启动（用到时自动启动）'}</div>
        <span>定时重建</span><div>${b.restart_min > 0 ? (b.next_restart ? `下次在 ${dur(Math.max(0, b.next_restart - b.now))} 后` : '浏览器启动后开始计时') : '已关闭'} · 已重建 ${b.restarts} 次${b.last_restart_reason ? `（最近：${b.last_restart_reason}）` : ''}</div>
      </div>`}
      <div className="form" style=${{ gridTemplateColumns: '96px minmax(0, 1fr)', marginTop: 10 }}>
        <${Field} label="自动重建" help=${['每隔多少分钟重建一次浏览器，0 = 不自动', '改完点底部「保存」']}><span className="lbl">每</span><${InputNumber} hideButtons value=${st.browser_restart_min} onChange=${set('browser_restart_min')} min=${0} style=${{ width: 100 }} suffix="分钟" /><//>
      </div>
    <//>`;
  }

  function SettingsPage({ refreshHealth }) {
    const [st, setSt] = useState(null);
    const [key, setKey] = useState('');
    const [busy, setBusy] = useState(false);
    const [test, setTest] = useState(null);
    const [orig, setOrig] = useState(null);
    const [cur, setCur] = useState('ai');
    const bodyRef = useRef(null);
    const load = async () => { try { const r = await api('/api/settings'); setSt(r); setOrig(r); } catch (e) { say.err(e, '读取设置失败'); } };
    useEffect(() => { load(); }, []);
    if (!st) return html`<div className="page"><${Spin} /></div>`;
    const SECTIONS = [['ai', 'AI 判断'], ['review', '核对'], ['collect', '图片采集'], ['browser', '浏览器'], ['ds', '数据源'], ['ailog', 'AI 调用记录']];
    const jump = (k) => { const el = document.getElementById('set-' + k); if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' }); setCur(k); };
    const onScroll = (e) => {
      const top = e.currentTarget.getBoundingClientRect().top + 60;
      let k = SECTIONS[0][0];
      for (const [x] of SECTIONS) { const el = document.getElementById('set-' + x); if (el && el.getBoundingClientRect().top <= top) k = x; }
      if (k !== cur) setCur(k);
    };
    const set = (k) => (v) => setSt((o) => ({ ...o, [k]: v }));
    const sw = (k) => html`<${Switch} checked=${!!st[k]} onChange=${set(k)} />`;
    const AI_FIELDS = ['ai_enabled', 'ai_base_url', 'ai_model', 'ai_web_search', 'ai_max_keyword', 'ai_min_confidence', 'ai_auto_approve', 'ai_timeout_s', 'ai_retries', 'ai_thinking', 'ai_mode'];
    const save = async () => {
      setBusy(true);
      try {
        const body = {};
        for (const k of [...AI_FIELDS, 'reviewer', 'throttle_ms', 'auto_search', 'auto_keep_similar', 'auto_approve', 'auto_approve_delay_ms', 'idle_skip',
          'idle_skip_sec', 'search_more', 'search_core_spots', 'max_extra', 'auto_address', 'auto_collect', 'collect_max_pages', 'collect_max_images',
          'collect_empty_pages', 'collect_limit_streak', 'collect_cooldown_min', 'collect_daily_poi_cap', 'browser_restart_min', 'face_auto', 'face_label', 'label_parallel', 'lt_auto_fix']) body[k] = st[k];
        if (key.trim()) body.ai_api_key = key.trim();
        const r = await post('/api/settings', body);
        setSt(r); setOrig(r); setKey('');
        window.dispatchEvent(new CustomEvent('hq:prefs', { detail: r })); // 核对面板立即用上新设置
        say.ok('设置已保存', '立即生效，不用重启'); refreshHealth && refreshHealth();
      } catch (e) { say.err(e, '保存失败'); }
      setBusy(false);
    };
    const clearKey = async () => {
      try { const r = await post('/api/settings', { ai_api_key: '__clear__' }); setSt(r); window.dispatchEvent(new CustomEvent('hq:prefs', { detail: r })); say.ok('API Key 已清除'); } catch (e) { say.err(e, '清除失败'); }
    };
    const runTest = async () => {
      setTest({ loading: true });
      const body = {}; for (const k of AI_FIELDS) body[k] = st[k];
      if (key.trim()) body.ai_api_key = key.trim();
      try { setTest(await post('/api/ai/test', body)); } catch (e) { setTest({ ok: false, error: e.message }); }
    };
    const keyHint = st.ai_key_set ? `已设置（${st.ai_api_key || 'config.yaml'}，来自${st.ai_key_source || '设置页'}）` : '火山方舟 API Key';
    const dirty = orig && (key.trim() || Object.keys(st).some((k) => JSON.stringify(st[k]) !== JSON.stringify(orig[k])));
    return html`<div className="page">
      <div className="set-wrap fill">
        <div className="set-nav">
          ${SECTIONS.map(([k, t]) => html`<a key=${k} className=${cur === k ? 'on' : ''} onClick=${() => jump(k)}>${t}</a>`)}
          <div className="muted sm set-store">保存位置 <${Help} text=${[`设置保存在：${st.settings_storage || '—'}`, (st.settings_storage || '').startsWith('MySQL') ? '删除浏览器目录也不会丢' : '连不上数据库，暂存文件']} /></div>
        </div>
        <div className="set-body" ref=${bodyRef} onScroll=${onScroll}>
        <${Card} id="set-ai" title="AI 判断" sub=${st.ai_enabled ? (st.ai_key_set ? '已启用' : '已启用，缺 API Key') : '未启用'} style=${{ flex: 'none' }}
          note="规则判不了的景区，让大模型判断每个携程 POI 是不是它"
          help=${['名称不一致、同名不同区、地址对不上这类交给 AI', '置信度够了就自动保留并通过，备注以「AI审核：」开头', '之后在核对页筛「AI 通过（待复核）」人工复核', '结果按景区缓存，不重复调用']}>
          <div className="form" style=${{ gridTemplateColumns: '96px minmax(0, 1fr)' }}>
            <${Field} label="启用" help=${['核对页搜完自动调用', '任务中心的批量自动审核也会用']}>${sw('ai_enabled')}<//>
            <${Field} label="判断范围"><${Select} value=${st.ai_mode || 'all'} onChange=${set('ai_mode')} style=${{ width: 420 }} optionList=${[
              { value: 'all', label: '每个景区都过 AI，判完直接审核完成（推荐，全程自动）' },
              { value: 'fallback', label: '只在规则判不了时用 AI，有把握才通过' }]} /><//>
            <${Field} label="接口地址"><${Input} value=${st.ai_base_url} onChange=${set('ai_base_url')} placeholder=${st.ai_defaults.ai_base_url} style=${{ flex: 1 }} /><//>
            <${Field} label="模型"><${Input} value=${st.ai_model} onChange=${set('ai_model')} placeholder=${st.ai_defaults.ai_model} style=${{ flex: 1 }} /><//>
            <${Field} label="API Key" help=${['也可写进 config.local.yaml 的 llm.api_key，或环境变量 ARK_API_KEY', '已设置时留空表示不修改']}>
              <${Input} mode="password" value=${key} onChange=${setKey} placeholder=${keyHint} style=${{ flex: 1 }} autoComplete="new-password" />
              ${st.ai_key_set && st.ai_key_source === '设置页' && html`<${Button} type="danger" theme="borderless" onClick=${clearKey}>清除<//>`}
            <//>
            <${Field} label="联网搜索" help=${['让模型先上网查（web_search）', '更准，但更慢、费用更高', '后面的数字是最多搜几个词']}>${sw('ai_web_search')}<span className="lbl">最多</span>
              <${InputNumber} hideButtons value=${st.ai_max_keyword} onChange=${set('ai_max_keyword')} min=${1} max=${10} disabled=${!st.ai_web_search} style=${{ width: 90 }} suffix="个词" /><//>
            <${Field} label="深度思考" help=${['默认关闭（请求带 thinking: disabled），更快更省', '输出固定非流式（stream: false），一次拿完整结果']}>${sw('ai_thinking')}<//>
            <${Field} label="自动完成" help=${(st.ai_mode || 'all') === 'all' ? ['AI 判完自动审核完成：是这个景区就自动保留，不是也完成', '只保留置信度 ≥ 这个值的 POI', '之后在核对页「AI 通过（待复核）」里人工复核']
              : ['置信度 ≥ 这个值时自动保留并审核通过', '低于这个只打标签、留给人']}>${sw('ai_auto_approve')}<span className="lbl">置信度 ≥</span>
              <${InputNumber} hideButtons value=${st.ai_min_confidence} onChange=${set('ai_min_confidence')} min=${0.5} max=${1} step=${0.05} precision=${2} style=${{ width: 90 }} /><//>
            <${Field} label="超时" help="单次请求最多等多久没返回算超时；连接被断开（10054）调大超时没用，调下面的重试"><${InputNumber} hideButtons value=${st.ai_timeout_s} onChange=${set('ai_timeout_s')} min=${10} max=${600} style=${{ width: 100 }} suffix="秒" /><//>
            <${Field} label="失败重试" help=${['连接被断开（10054）/ 超时 / 限流 / 服务端 5xx 自动重试', '间隔 2、4、8、16、30 秒', '全部失败才记为这条失败']}><${InputNumber} hideButtons value=${st.ai_retries} onChange=${set('ai_retries')} min=${0} max=${10} style=${{ width: 100 }} suffix="次" /><//>
            <${Field} label="标注任务并行" help=${['AI 标注任务同时最多跑几个，默认 3', '不同数据集（CS / GE / NAR / SEN / IMG）并行；同一个数据集的任务一个一个跑，避免重复标同一批数据', '每个任务里还有自己的「并发」：总的同时调用数 ≈ 并行任务数 × 每个任务的并发，模型限流时调小', '改了立即生效：在跑的不受影响，排队的按新的上限开']}><${InputNumber} hideButtons value=${st.label_parallel} onChange=${set('label_parallel')} min=${1} max=${5} style=${{ width: 100 }} suffix="个" /><//>
            <${Field} label="启动时自检修复" help=${['服务启动后，库里以前生成、标了需复核的数据自动建「自修复_数据集_…」任务排队跑（CS / GE / NAR 各一个）',
              'CS 样本：会话设定改成实际 → 模型自查自修 → 复检；GE / NAR 样本：模型对照知识自查自修 → 按生成规则复检；样本改了思维链跟着重写', '思维链：程序改对轮次、槽位类型 → 带着校验问题让模型自修',
              '已有自检修复任务的数据集不另建，在最近那个任务里接着修剩下的', '每条只自动修一次；修不好的仍是需复核，留给人工', '要用模型、会占同一数据集的排队，不想跑就关掉；在跑的任务可以直接停止']}>${sw('lt_auto_fix')}<//>
            <${Field} label="">
              <${Button} onClick=${runTest} loading=${test && test.loading} icon=${html`<${Ic.IconPulse} />`}>测试连接<//>
              <${Help} text="用当前填的（还没保存的也算）试一次" />
            <//>
          </div>
          ${test && !test.loading && (test.ok
            ? html`<${Notice} type="success" title=${`连通了 · 用时 ${test.elapsed} 秒`} style=${{ marginTop: 14 }}>
                <${Points} style=${{ marginTop: 6, gap: 6 }} items=${[['ok', html`模型 <b>${test.model}</b> · 深度思考${test.thinking ? '开' : '关'} · 非流式${test.web_search ? ' · 联网搜索' : ''}`],
                  ['file', html`返回：${test.text}`], test.note ? ['info', test.note] : null, test.request_id ? ['link', html`request_id <code>${test.request_id}</code>`] : null]} /><//>`
            : html`<${Notice} title="没连通" err=${test.error + (test.request_id ? `（request_id ${test.request_id}）` : '') + (test.raw ? `；原始返回：${test.raw}` : '')} style=${{ marginTop: 14 }} />`)}
        <//>
          <${Card} id="set-review" title="核对" style=${{ flex: 'none' }}>
            <div className="form" style=${{ gridTemplateColumns: '96px minmax(0, 1fr)' }}>
              <${Field} label="核对人" help="写入审核记录的 reviewer"><${Input} value=${st.reviewer} onChange=${set('reviewer')} style=${{ width: 220 }} /><//>
              <${Field} label="自动搜索" help=${['① 打开景区时自动搜景区名', '② 没通过再搜别名', '③ 再搜核心景点，最多几个']}>${sw('auto_search')}<span className="lbl">景区名</span>${sw('search_more')}<span className="lbl">别名</span>
                ${sw('search_core_spots')}<span className="lbl">核心景点</span><${InputNumber} hideButtons value=${st.max_extra} onChange=${set('max_extra')} min=${0} max=${20} style=${{ width: 80 }} suffix="个" /><//>
              <${Field} label="自动保留" help="地址相近、名称一致 / 子景点且同省市区的自动保留">${sw('auto_keep_similar')}<//>
              <${Field} label="自动通过" help="倒计时结束自动审核通过">${sw('auto_approve')}<${InputNumber} hideButtons value=${st.auto_approve_delay_ms} onChange=${set('auto_approve_delay_ms')} min=${0} step=${500} style=${{ width: 110 }} suffix="毫秒" /><//>
              <${Field} label="无人接管" help="没人操作就跳过、进入下一个">${sw('idle_skip')}<${InputNumber} hideButtons value=${st.idle_skip_sec} onChange=${set('idle_skip_sec')} min=${3} style=${{ width: 90 }} suffix="秒" /><//>
              <${Field} label="搜索间隔" help="两次携程搜索的最小间隔"><${InputNumber} hideButtons value=${st.throttle_ms} onChange=${set('throttle_ms')} min=${500} step=${100} style=${{ width: 120 }} suffix="毫秒" /><//>
              <${Field} label="补全地址" help="搜索后自动打开详情页补地址（较慢）">${sw('auto_address')}<//>
            </div>
          <//>
          <${Card} id="set-collect" title="图片采集" style=${{ flex: 'none' }}>
            <div className="form" style=${{ gridTemplateColumns: '96px minmax(0, 1fr)' }}>
              <${Field} label="边核对边采集" help="审核通过后自动采集图片">${sw('auto_collect')}<//>
              <${Field} label="每个 POI" help=${['最多采几页、几张', '连续几页没有新图就换下一个 POI']}><span className="lbl">最多</span><${InputNumber} hideButtons value=${st.collect_max_pages} onChange=${set('collect_max_pages')} min=${1} style=${{ width: 90 }} suffix="页" />
                <${InputNumber} hideButtons value=${st.collect_max_images} onChange=${set('collect_max_images')} min=${0} style=${{ width: 100 }} suffix="张" />
                <span className="lbl">连续无新图</span><${InputNumber} hideButtons value=${st.collect_empty_pages} onChange=${set('collect_empty_pages')} min=${0} style=${{ width: 90 }} suffix="页" /><//>
              <${Field} label="被限流时" help=${['连续几个 POI 疑似限流就暂停', '暂停多少分钟，到时间自动继续']}><span className="lbl">连续</span><${InputNumber} hideButtons value=${st.collect_limit_streak} onChange=${set('collect_limit_streak')} min=${1} style=${{ width: 80 }} suffix="个" />
                <span className="lbl">暂停</span><${InputNumber} hideButtons value=${st.collect_cooldown_min} onChange=${set('collect_cooldown_min')} min=${1} style=${{ width: 100 }} suffix="分钟" /><//>
              <${Field} label="人脸打码" help="采到的新图自动检测人脸、记下打码区（本地模型，不调 AI）">${sw('face_auto')}<//>
              <${Field} label="标注前打码" help="AI 标注（IMG / SEN）把图片发给模型前，先给人脸打码">${sw('face_label')}<//>
              <${Field} label="每日上限" help=${['每天最多采多少个 POI', '0 = 不限；到了暂停到第二天']}><${InputNumber} hideButtons value=${st.collect_daily_poi_cap} onChange=${set('collect_daily_poi_cap')} min=${0} style=${{ width: 110 }} suffix="个 POI" /><//>
            </div>
          <//>
          <div id="set-browser"><${BrowserCard} st=${st} set=${set} /></div>
          <div id="set-ds"><${DataSourcesCard} /></div>
          <div id="set-ailog"><${AILog} style=${{ flex: 'none', height: 420 }} /></div>
          <div style=${{ height: 40 }}></div>
        </div>
      </div>
      <div className=${'set-save' + (dirty ? ' dirty' : '')}>
        <span className="sm">${dirty ? '有未保存的修改' : '所有设置已保存'}</span>
        <${Help} text=${['AI 判断、核对、图片采集、浏览器的改动点这里保存', '数据源在自己的卡片里单独保存']} />
        <span style=${{ flex: 1 }}></span>
        ${dirty && html`<${Button} onClick=${() => { setSt(orig); setKey(''); }}>撤销<//>`}
        <${Button} theme="solid" onClick=${save} loading=${busy} disabled=${!dirty}>保存<//>
      </div>
    </div>`;
  }

  const parseYmd = (v) => (v && /^\d{8}$/.test(v) ? new Date(+v.slice(0, 4), +v.slice(4, 6) - 1, +v.slice(6)) : null);
  const tdReview = (r, why) => (r.needs_review ? whyTip(html`<${Tag} size="small" color="amber">需复核<//>`, '要复核的地方', why)
    : html`<${Tag} size="small" color="green">通过<//>`);
  const tdTime = (v) => html`<span className="num sm nw muted" title=${v || ''}>${(v || '').slice(5, 16) || '—'}</span>`;





  /** 断点水印：这个数据集已完成多少个生成单元；停掉再开始会跳过它们接着跑 */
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
  const lbResultTag = (r) => { const k = r.label_result_type || r.result_type; const [t, c] = LB_RESULT[k] || ['—', 'grey']; return stTag(c, t, { mismatch: 'IconCrossCircleStroked' }[k]); };
  const lbConsist = (v) => (v == null ? html`<span className="muted sm">—</span>` : v ? html`<span className="lb-ok sm">与来源一致</span>` : html`<span className="lb-bad sm">与来源不一致</span>`);

  /** 标注结果导出：只有两种——完整结构 JSONL、微调 JSONL（选一种训练框架的格式，记住上次的选择）。
   *  styles：这个数据集支持的微调格式 {style: 导出 fmt}；fullFmt：完整结构用的 fmt。 */
  const SFT_STYLE = [
    ['think', '通用', '<think>感知 + 推理</think><answer>结果</answer>，大多数框架都能直接用'],
    ['split', '推理单独字段', 'reasoning_content 放推理，content 只放结果（DeepSeek-R1 风格）'],
    ['swift', 'ms-swift / LLaMA-Factory', 'messages + images，文字里用 <image> 占位'],
    ['sharegpt', 'ShareGPT', 'conversations + images'],
    ['alpaca', 'Alpaca', 'instruction / input / output + images'],
  ];
  const lsGet = (k, d) => { try { return localStorage.getItem(k) || d; } catch (e) { return d; } };
  const lsSet = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* 无痕模式 */ } };
  function ExportButton({ name, total, sftTotal, filtered, fullFmt, fullNote, styles, urlOf, disabled }) {
    const [open, setOpen] = useState(false);
    const [kind, setKind] = useState(() => lsGet('hq_export_kind', 'full'));
    const avail = SFT_STYLE.filter(([k]) => styles[k]);
    const [style, setStyle] = useState(() => lsGet('hq_sft_style', 'think'));
    const st = styles[style] ? style : 'think';
    const n = kind === 'sft' ? sftTotal : total;
    const go1 = () => {
      lsSet('hq_export_kind', kind); lsSet('hq_sft_style', st);
      window.location.href = urlOf(kind === 'sft' ? styles[st] : fullFmt);
      setOpen(false);
    };
    return html`<${React.Fragment}>
      <${Button} theme="solid" disabled=${disabled} icon=${html`<${Ic.IconDownload} />`} onClick=${() => setOpen(true)}>导出<//>
      <${Modal} title=${`导出 ${name}`} visible=${open} onCancel=${() => setOpen(false)} width=${520}
        footer=${html`<${Button} onClick=${() => setOpen(false)}>取消<//><${Button} theme="solid" disabled=${n === 0} icon=${html`<${Ic.IconDownload} />`} onClick=${go1}>下载 JSONL${n != null ? `（${fmt(n)} 条）` : ''}<//>`}>
        <div className="exp-opts">
          <label className=${'exp-opt' + (kind === 'full' ? ' on' : '')} onClick=${() => setKind('full')}>
            <${Radio} checked=${kind === 'full'} />
            <div><b>完整结构 JSONL <${Help} text=${fullNote} /></b><span className="muted sm">${total != null ? `${filtered ? '按当前筛选 ' : ''}${fmt(total)} 条` : ''}</span></div>
          </label>
          <label className=${'exp-opt' + (kind === 'sft' ? ' on' : '')} onClick=${() => setKind('sft')}>
            <${Radio} checked=${kind === 'sft'} />
            <div><b>微调 JSONL <${Help} text=${['直接喂给训练框架', '只出质检通过的', ...avail.map(([k, t]) => `${t}：${(SFT_STYLE.find(([x]) => x === k) || [])[2] || ''}`)]} /></b><span className="muted sm">${sftTotal != null ? `${fmt(sftTotal)} 条` : ''}</span>
              ${kind === 'sft' && html`<div className="exp-fmt" onClick=${(e) => e.stopPropagation()}>
                <span className="muted sm">格式</span>
                <${Select} value=${st} onChange=${setStyle} style=${{ width: 220 }} size="small"
                  optionList=${avail.map(([k, t]) => ({ value: k, label: t }))} />
              </div>`}
            </div>
          </label>
        </div>
      <//>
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
            ${(d.mask_regions || []).map((r, i) => html`<div key=${'m' + i} className="mreg" title="人脸已打码"
              style=${{ left: r.bbox[0] / 10 + '%', top: r.bbox[1] / 10 + '%', width: (r.bbox[2] - r.bbox[0]) / 10 + '%', height: (r.bbox[3] - r.bbox[1]) / 10 + '%' }}></div>`)}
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
          <h4>① 三个候选 <${Help} text="来源 / 干扰项不给模型看，模型盲选" /></h4>
          <div className="lb-cands">${rec.candidates.map((c) => html`<div key=${c.no} className=${'lb-cand' + (c.decision === '选中' ? ' on' : '')}>
            <div className="h"><b className="no">${c.no}</b><b className="ell">${c.scenic_name}</b>
              <${Tag} size="small" color=${LB_DEC[c.decision] || 'grey'}>${c.decision || '—'}<//></div>
            <div className="m sm">${[c.city, [c.main_type, c.sub_type].filter(Boolean).join('·'), c.grade].filter(Boolean).join(' · ')}</div>
            <div className="m sm"><${Tag} size="small" color=${c.role === '来源' ? 'violet' : 'white'}>${c.role}<//> <span className="muted">${c.role === '来源' ? '' : c.pick_rule}</span></div>
            <div className="r">${c.reason || '—'}</div>
          </div>`)}</div>
          <h4>② 图特征（感知层） <span className="muted sm">${rec.features.length} 条 · ${boxes.length} 条带 bbox</span> <${Help} text="鼠标停在一条特征上，左图高亮它的 bbox" /></h4>
          ${rec.features.length ? html`<div className="lb-feats">${rec.features.map((f) => html`<div key=${f.seq} onMouseEnter=${() => setHl(f.seq)} onMouseLeave=${() => setHl(null)}>
            <b className="num muted">${f.seq}</b><${Tag} size="small" color="blue">${f.type}<//><span>${f.desc}</span>
            ${f.bbox ? html`<span className="muted sm num">[${f.bbox.join(',')}]</span>` : f.type === '环境光线' ? html`<span className="muted sm">整图</span>` : html`<span className="lb-warn sm">未定位</span>`}</div>`)}</div>` : html`<div className="muted sm">—</div>`}
        </div>
      </div>
      <h4>③ 推理链 <${Help} text="主体形态 → 材质结构 → 环境光线 → 逐一排除 → 结论" /></h4>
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
      ${big && html`<${ImagePreview} src=${(d.mask_regions || []).length ? `/api/images/masked?image_id=${rec.image.image_id}` : rec.image.image_url} visible=${big} onVisibleChange=${setBig} />`}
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
    const copy = async (o) => { try { await navigator.clipboard.writeText(JSON.stringify(o, null, 2)); say.ok('已复制'); } catch (e) { say.warn('没能复制', '浏览器不允许网页写剪贴板，手动选中复制'); } };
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
      ${err ? html`<${Notice} title="读不到这条标注" err=${err} />` : !d ? html`<div style=${{ padding: 40, textAlign: 'center' }}><${Spin} /></div>` : html`<${LbView} d=${d} />`}
    <//>`;
  }

  /** 处理记录里的一条：候选 → 每次发给模型的提示词 / 原始返回（质检没过会带着问题重写）→ 结果 */
  function LbRunSheet({ jobId, n, onClose, url }) {
    const [d, setD] = useState(null);
    useEffect(() => { setD(null); if (n) api(url ? `${url}/${n}` : `/api/label/run_item/${jobId}/${n}`).then(setD).catch((e) => setD({ error: e.message })); }, [jobId, n, url]);
    const ex = (d && d.exchange) || {};
    return html`<${SideSheet} visible=${!!n} onCancel=${onClose} closeOnEsc width=${1100} title=${d && d.img ? `数据交换 · ${d.img.scenic_name} · ${d.img.image_id}` : '数据交换'}>
      ${!d ? html`<${Spin} />` : html`<div className="xchg">
        <div className="col">
          <h4>① 图片与候选</h4>
          ${d.img && html`<div className="lb-thumb-l"><${MaskedImg} fit="contain" src=${d.img.image_url} regions=${ex.masks} /></div>`}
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
            <div style=${{ marginTop: 10 }}><a onClick=${() => { onClose(); go('label', { ds: 'img', view: 'results', sid: d.record.label_task_id }); }}>在标注结果里打开</a></div>`
            : html`<${Notice} title="这一条没有标注结果" err=${d.error || '模型没有返回可用内容'} />`}
        </div>
      </div>`}
    <//>`;
  }

  // ------------------------------------------------------------ AI 标注任务：每个数据集新建任务 → 后台排队依次跑（CS / GE / NAR 从生成训练数据到思维链一套做完，IMG 直接标注）
  const LT_DS = [['img', 'IMG 景点图像识别'], ['cs', 'CS 智能客服'], ['ge', 'GE 讲解内容评价'], ['nar', 'NAR 个性化讲解'], ['sen', 'SEN 评价情感']];
  const LT_GEN = ['cs', 'ge', 'nar'];
  const LT_NAME = Object.fromEntries(LT_DS);
  const LT_ST = { created: ['grey', '未开始'], queued: ['light-blue', '排队中'], running: ['blue', '运行中'], done: ['green', '完成'], failed: ['red', '失败'], cancelled: ['grey', '已停止'], interrupted: ['orange', '中断'] };
  const ltTag = (s) => { const [c, t] = LT_ST[s] || ['grey', s]; return stTag(c, t, { created: 'IconMinusCircle', cancelled: 'IconStop', interrupted: 'IconPause' }[s]); };
  const LT_ACT = { generate: '生成 + 思维链', fill: '补写 / 复查思维链', label: '直接标注', fix: '自检修复历史需复核' };
  const LT_CS_MODE = { rewrite: '改写真实对话', expand: '按景区数据扩展' };
  const LT_TD = { cs: 'cs', ge: 'eval', nar: 'narr' };
  const LT_GEN_DEF = { on: false, count: 100, mode: 'rewrite', topics: [], kb: [] };
  const LT_COM_DEF = { scenic_city: '', scenic: '', grade: [], only_approved: false, workers: 3, ai_model: '', data_dir: '' };
  const LT_FILL_DEF = { method: '', limit: 0, workers: 4, recheck: false, ai_model: '' };
  const SEN_DEF = { scope: 'todo', scenic: '', channel: '', date_from: '', date_to: '', limit: 50, workers: 3, retry: 1, ai_model: '', relabel: false };
  // 评论表 channel 列的取值 → 中文名（和 sen_codes.CHANNELS 一致；页面元数据里有就用后端的）
  const SEN_CHANNELS = { weibo: '微博', douyin: '抖音', kuaishou: '快手', xiaohongshu: '小红书', ctrip: '携程', tongcheng: '同程' };
  const senCh = (v) => String(v || '').split(',').filter(Boolean).map((c) => SEN_CHANNELS[c] || c).join('、');
  const SEN_POL = { 正面: 'green', 中性: 'grey', 负面: 'red' };
  const senDay = (d) => { const v = ymd(d); return v ? `${v.slice(0, 4)}-${v.slice(4, 6)}-${v.slice(6)}` : ''; };
  const LT_PARAM = { count: '生成条数', mode: '方式', method: '方式', scenic_city: '城市', city: '城市', scenic: '景区', grade: '等级', only_approved: '只要已审核',
    topics: '主题', kb: '知识来源', limit: '本次最多', recheck: '按当前口径复查', file: '图片来源', per_poi: '每个 POI 最多', variants: '每张几版', retry: '质检没过重写',
    workers: '并发', ai_model: '模型', ai_web_search: '联网搜索', data_dir: '数据目录', scope: '范围', channel: '渠道', date_from: '发布起', date_to: '发布止', relabel: '已标过的也重标' };
  const ltSplit = (v) => (Array.isArray(v) ? v : String(v || '').split(',').filter(Boolean));
  // SEN 范围：名字说人话，下拉里每项下面一行说明（和 sen_label.SCOPES / SCOPE_DESC 一致；页面元数据里有就用后端的）
  const SEN_SCOPE = { todo: '新评论：还没标过的（flag 0）', review: '复核件重标：AI 拿不准的（flag 6）', redo: '全部重标：AI 标过的（flag 4、6）', discarded: '口径修正：旧规则标成剔除的' };
  const SEN_SCOPE_DESC = { todo: '评论表里还没有 AI 标注的新评论，第一次标',
    review: 'flag 6 的：客户自己 AI 标成需复核的 + 工作台之前标成需复核的；工作台标过的（思维链表有记录）默认跳过，只标客户的',
    redo: 'flag 4、6 的：客户自己 AI 标的 + 工作台之前标的；工作台标过的（思维链表有记录）默认跳过，只标客户的',
    discarded: '工作台用旧规则（12-08 前）标成「纯情绪无实体」等剔除类别的，按新规则（只剔除广告）重标' };
  const ltVal = (k, v) => (v === true ? '是' : v === false ? '否' : k === 'mode' || k === 'method' ? (LT_CS_MODE[v] || v) : k === 'scope' ? (SEN_SCOPE[v] || v) : k === 'channel' ? senCh(v) : Array.isArray(v) ? v.join('、') : String(v));

  /** 任务的条数：标注表里数出来的（t.table：删了就少）优先，没有的（失败、调用次数等）用运行时的累计（t.stats） */
  const ltNum = (t) => { const s = t.stats || {}, c = t.table; return (k) => (c ? c[k] : s[k]) || 0; };
  const ltTableLine = (t) => {
    const c = t.table;
    if (!c) return '';
    return c.target ? `已标注 ${fmt(c.labeled)} / ${fmt(c.target)}${c.pending ? ` · 待标注 ${fmt(c.pending)}` : ''}` : `已标注 ${fmt(c.labeled)}`;
  };

  function ltStats(t) {
    const s = t.stats || {}, v = ltNum(t), c = t.table;
    const n = (k) => fmt(v(k));
    const head = (x) => [ltTableLine(t), x].filter(Boolean).join(' · ');
    if (t.dataset === 'sen') return head(`${c ? '' : `标注 ${fmt((s.ok || 0) + (s.review || 0))}${s.total != null ? ` / ${fmt(s.total)}` : ''} · `}`
      + (c && c['s_正面'] == null ? `通过 ${n('ok')}` : `正面 ${n('s_正面')} · 中性 ${n('s_中性')} · 负面 ${n('s_负面')} · 剔除 ${n('s_剔除')}`)
      + ` · 需复核 ${n('review')}${s.failed ? ` · 失败 ${fmt(s.failed)}` : ''}`);
    if (t.dataset === 'img') return head(`选中 ${n('match')} · 无法判断 ${n('unsure')} · 错配 ${n('mismatch')} · 无效 ${n('invalid')} · 需复核 ${n('review')}${s.fail ? ` · 失败 ${fmt(s.fail)}` : ''}`);
    if (t.action === 'fix') return `样本 修好 ${fmt(s.self_fixed || 0)}${s.samples != null ? ` / ${fmt(s.samples)}` : ''} · 仍需复核 ${fmt(s.still_review || 0)} · `
      + `思维链${s.cot_todo != null ? ` ${fmt(s.cot_todo)} 条` : ''} 通过 ${fmt(s.cot_ok || 0)} · 需复核 ${fmt(s.cot_review || 0)} · 失败 ${fmt(s.cot_failed || 0)}`;
    if (t.action === 'fill') return `补写 ${fmt(s.total || 0)}${s.todo != null ? ` / ${fmt(s.todo)}` : ''} · 通过 ${fmt(s.cot_ok || 0)} · 需复核 ${fmt(s.cot_review || 0)} · 失败 ${fmt(s.cot_failed || 0)}${s.outdated ? ` · 不符口径 ${fmt(s.outdated)}` : ''}`;
    const target = (t.params || {}).count;
    return (c ? ltTableLine(t) : `生成 ${n('ok')}${target ? ` / ${fmt(target)}` : ''}`)
      + ` · 需复核 ${n('review')} · 思维链 通过 ${n('cot_ok')} / 复核 ${n('cot_review')} / ${c ? `没有 ${n('no_cot')}` : `失败 ${n('cot_failed')}`}`
      + ((s.rejected || 0) + (s.failed || 0) ? ` · 不合格 / 调用失败 ${fmt((s.rejected || 0) + (s.failed || 0))}` : '');
  }

  function LtProgress({ t, h = 6 }) {
    if (!t.total) return null;
    const left = t.table && t.table.target ? t.table.pending : 0;
    return html`<div style=${{ display: 'flex', alignItems: 'center', gap: 8 }}
        title=${t.table && t.table.target ? `标注表里本任务现有 ${fmt(t.table.labeled)} 条，目标 ${fmt(t.table.target)} 条${left ? `，还差 ${fmt(left)} 条` : ''}（审核时删了会退回去）` : ''}>
      <${Progress} percent=${pct(Math.min(t.done, t.total), t.total)} showInfo=${false} style=${{ flex: 1, margin: 0, height: h }} stroke="#6c4dff" />
      <span className="num sm nw">${fmt(t.done)} / ${fmt(t.total)}${left ? html` <span style=${{ color: '#9a5b00' }}>待 ${fmt(left)}</span>` : ''}</span></div>`;
  }

  let ltEdit = null;  // 打开「编辑任务」弹窗（全局的 LtEditHost 挂上来：AI 标注页、任务中心、任务详情的「编辑」都用它）

  /** 编辑任务弹窗：挂在页面最外层，哪个页面点「编辑」都能打开；表单和新建共用 */
  function LtEditHost({ cities }) {
    const [t, setT] = useState(null);
    const [meta, setMeta] = useState(null);
    ltEdit = (row) => {
      setMeta(null); setT(row);
      api('/api/lt/meta').then(setMeta).catch((e) => { say.err(e, '打不开编辑'); setT(null); });
    };
    if (!t || !meta) return null;
    return html`<${LtCreate} key=${t.id} ds=${t.dataset} edit=${t} meta=${meta} cities=${cities} onClose=${() => setT(null)} onDone=${() => setT(null)} />`;
  }

  /** 任务上的操作：开始 / 继续 / 停止 / 移出队列 / 编辑 / 删除记录 */
  function LtOps({ t, onChanged, size = 'small' }) {
    const act = async (fn, ok) => { try { const r = await fn(); if (r && r.message) say.info(r.message); else if (ok) say.ok(ok); onChanged && onChanged(r); } catch (e) { say.err(e, '操作没成功'); } };
    const live = ['running', 'queued'].includes(t.status);
    return html`<span className="toolbar lt-ops" onClick=${(e) => e.stopPropagation()}>
      ${live ? html`<${Button} size=${size} type="danger" disabled=${t.cancel} icon=${html`<${Ic.IconStop} />`}
          onClick=${() => act(() => post(`/api/lt/tasks/${t.id}/stop`), t.status === 'queued' ? '已移出队列' : '正在停止…')}>${t.status === 'queued' ? '移出队列' : t.cancel ? '停止中' : '停止'}<//>`
        : t.status !== 'done' ? html`<${Tooltip} content="按同样的参数排队再跑：有断点水印，已完成的不重复调用模型；标到标注表里本任务够目标条数为止（已标的算在里面）"><${Button} size=${size} icon=${html`<${Ic.IconPlay} />`}
          onClick=${() => act(() => post(`/api/lt/tasks/${t.id}/start`), '已排队')}>${t.status === 'created' ? '开始' : '继续'}<//><//>`
        : t.table && t.table.pending > 0 && html`<${Tooltip} content=${`跑完后审核删了一些：标注表里本任务还差 ${fmt(t.table.pending)} 条。点这里排队接着标，补满到 ${fmt(t.table.target)} 条（不是从头再标一批）`}>
          <${Button} size=${size} icon=${html`<${Ic.IconPlay} />`} onClick=${() => act(() => post(`/api/lt/tasks/${t.id}/start`), '已排队，接着补满')}>补满<//><//>`}
      ${t.status !== 'running' && t.action !== 'fix' && html`<${Tooltip} content="修改任务名称、参数（数据集和任务类型不能改）；改完点「继续」按新参数接着跑，本任务已标过的不重标">
        <${Button} size=${size} theme="borderless" type="tertiary" icon=${html`<${Ic.IconEdit} />`} onClick=${() => ltEdit && ltEdit(t)}>${size === 'small' ? '' : '编辑'}<//><//>`}
      ${t.status !== 'running' && html`<${Button} size=${size} theme="borderless" type="tertiary" icon=${html`<${Ic.IconDelete} />`}
        onClick=${() => confirmBox({ title: `删除任务记录 #${t.id}`, danger: true, okText: '删除',
          points: [['del', '删掉这条运行记录：参数、进度、日志'], ['keep', '标注结果不动，在「标注结果」里照常能看、能导出']],
          onOk: () => act(() => del(`/api/lt/tasks/${t.id}`), '任务记录已删除') })} />`}
    </span>`;
  }

  function LtTaskList({ ds, tick, onOpen }) {
    const [d, refresh] = usePoll(() => api(`/api/lt/tasks?ds=${ds}&limit=200`), 2000, [ds, tick]);
    const cols = [
      { title: '#', dataIndex: 'id', width: 76, sorter: (a, b) => (Number(a.id) || 0) - (Number(b.id) || 0), render: (v) => html`<span className="num muted">#${v}</span>` },
      { title: '任务', dataIndex: 'name', render: (v, r) => html`<div className="cell-2"><div className="t ell" title=${v}>${v}</div>
        <div className="d ell">${ds ? '' : `${LT_NAME[r.dataset] || r.dataset} · `}${LT_ACT[r.action] || r.action}${r.created_by ? ' · ' + r.created_by : ''}</div></div>` },
      { title: '状态', dataIndex: 'status', width: 90, render: (v) => ltTag(v) },
      { title: '阶段 / 进度', dataIndex: 'done', width: 260, render: (v, r) => html`<div className="cell-2">
        <div className="sm ell">${r.status === 'running' ? (r.stage_name || '准备中') : r.status === 'queued' ? (r.wait === 'same_ds' ? '排队：等同数据集的任务跑完' : '排队：等空位') : r.status === 'done' ? (r.table && r.table.pending ? `完成 · 标注表里还差 ${fmt(r.table.pending)} 条` : '全部完成') : (r.stage_name ? `停在：${r.stage_name}` : '—')}</div>
        <${LtProgress} t=${r} /></div>` },
      { title: '统计', dataIndex: 'stats', render: (v, r) => html`<div className="cell-2"><div className="sm ell" title=${ltStats(r)}>${ltStats(r)}</div>
        ${r.error ? html`<div className="d ell" style=${{ color: '#c62828' }} title=${r.error}>${r.error}</div>` : ''}</div>` },
      { title: '时间', dataIndex: 'created_at', width: 150, sorter: (a, b) => String(a.started_at || a.created_at || '').localeCompare(String(b.started_at || b.created_at || '')), render: (v, r) => html`<div className="cell-2"><div className="num sm nw">${(r.started_at || v || '').slice(5, 16)}</div>
        <div className="d num nw">${r.finished_at ? '→ ' + r.finished_at.slice(5, 16) : ''}</div></div>` },
      { title: '', dataIndex: 'op', width: 196, align: 'right', render: (v, r) => html`<${LtOps} t=${r} onChanged=${refresh} />` },
    ];
    const box = useRef(null); const h = useHeight(box);
    return html`<${Card} title=${ds ? '标注任务' : 'AI 标注任务（全部数据集）'} className="fill" bodyClass="flush"
        sub=${d ? `共 ${fmt(d.total)} 个${d.running ? ` · 在跑 ${d.running} / ${d.parallel}` : ''}` : ''} note="点一行看详情" help=${[`按创建顺序排队，同时最多跑 ${(d && d.parallel) || 3} 个（设置 → AI 判断 → 标注任务并行）`, '不同数据集并行；同一个数据集的任务一个一个跑，避免重复标同一批数据', '停了的任务点「继续」会接着跑',
          '进度和条数都是从标注表里数的：审核时删了会退回去，在跑的任务会接着标补满；跑完的任务删了之后点「补满」']}
        extra=${html`<${Button} icon=${html`<${Ic.IconRefresh} />`} onClick=${refresh}>刷新<//>`}>
      <div className="fill" ref=${box}>${h > 0 && html`<${Table} size="middle" columns=${cols} dataSource=${(d && d.items) || []} rowKey="id" pagination=${false}
        scroll=${{ y: h - 41 }} empty=${html`<${Empty} description="还没有标注任务：点右上角「新建标注任务」" />`}
        onRow=${(r) => ({ onClick: () => onOpen(r.id, r), style: { cursor: 'pointer' } })} />`}</div>
    <//>`;
  }

  function LtTaskDetail({ id, onBack }) {
    const [d, refresh] = usePoll(() => api(`/api/lt/tasks/${id}`).catch((e) => ({ error: e.message })), 1500, [id]);
    if (!d) return html`<div style=${{ padding: 40, textAlign: 'center' }}><${Spin} /></div>`;
    if (d.error) return html`<${Card} title=${`任务 #${id}`}><${Notice} title="读不到这个任务" err=${d.error} style=${{ margin: '0 18px 12px' }} /><a style=${{ margin: '0 18px' }} onClick=${onBack}>← 返回任务列表</a><//>`;
    return html`<${LtTaskBody} d=${d} refresh=${refresh} onBack=${onBack} />`;
  }

  function LtTaskBody({ d, refresh, onBack }) {
    const t = d.task, s = t.stats || {}, p = t.params || {};
    const img = t.dataset === 'img', sen = t.dataset === 'sen';
    const [cur, setCur] = useState(0);
    const box = useRef(null); const h = useHeight(box);
    const idx = d.stages.findIndex(([k]) => k === t.stage);
    const stepCls = (i) => (t.status === 'done' ? 'done' : i < idx ? 'done' : i === idx ? (t.status === 'running' ? 'on' : 'stop') : '');
    const chip = (k, v, cls) => html`<div key=${k} className=${'lt-tile ' + (cls && v ? cls : '')}><em>${k}</em><b>${typeof v === 'number' ? fmt(v) : v}</b></div>`;
    // 条数从标注表里数（t.table：审核时删了就少）；失败、调用次数这类不进标注表的用运行时累计（stats）
    const c = t.table, v = ltNum(t);
    const head = c ? [chip('目标', c.target ?? '不限'), chip(t.action === 'generate' ? '已生成' : '已标注', c.labeled),
      ...(c.target ? [chip('待标注', c.pending, 'warn')] : [])] : [];
    const chips = [...head, ...(sen ? [...(c ? [] : [chip('要标', s.total ?? '—')]), chip('通过', v('ok')), chip('需复核', v('review'), 'warn'), chip('失败', s.failed || 0, 'bad'),
      chip('正面', v('s_正面')), chip('中性', v('s_中性')), chip('负面', v('s_负面')), chip('剔除', v('s_剔除')), chip('写回评论表', s.written || 0)]
      : img ? [chip('选中', v('match')), chip('与来源一致', v('consistent')), chip('不一致', v('inconsistent'), 'warn'), chip('无法判断', v('unsure')),
      chip('错配', v('mismatch')), chip('预检无效', v('invalid')), chip('需复核', v('review'), 'warn'), chip('失败', s.fail || 0, 'bad')]
      : t.action === 'fix' ? [chip('要修的样本', s.samples ?? '—'), chip('样本修好', s.self_fixed || 0), chip('样本仍需复核', s.still_review || 0, 'warn'),
        chip('要修的思维链', s.cot_todo ?? '—'), chip('思维链通过', s.cot_ok || 0), chip('思维链需复核', s.cot_review || 0, 'warn'), chip('思维链失败', s.cot_failed || 0, 'bad'),
        ...(s.cot_fixed ? [chip('程序改对', s.cot_fixed)] : [])]
      : t.action === 'fill' ? [chip('要补写', s.todo ?? '—'), chip('已补写', s.total || 0), chip('通过', s.cot_ok || 0), chip('需复核', s.cot_review || 0, 'warn'),
        chip('失败', s.cot_failed || 0, 'bad'), chip('已有跳过', s.skipped || 0), chip('不符口径', s.outdated || 0)]
        : [...(c ? [] : [chip('目标', p.count || 0), chip('已生成', s.ok || 0)]), chip('样本需复核', v('review'), 'warn'), ...(s.self_fixed ? [chip('自检自修好', s.self_fixed)] : []), chip('不合格', s.rejected || 0, 'warn'), chip('调用失败', s.failed || 0, 'bad'),
          ...(s.skipped ? [chip('跳过·非本景区', s.skipped)] : []), chip('思维链通过', v('cot_ok')), chip('思维链需复核', v('cot_review'), 'warn'),
          c ? chip('没有思维链', c.no_cot || 0, 'bad') : chip('思维链失败', s.cot_failed || 0, 'bad'),
          ...(s.repair && s.repair.total ? [chip('补写', `${fmt(s.repair.ok + s.repair.review)} / ${fmt(s.repair.total)}`)] : [])])];
    const params = Object.entries(p).filter(([k, v]) => LT_PARAM[k] && v !== '' && v != null && v !== false && !(Array.isArray(v) && !v.length) && !(k === 'mode' && t.dataset !== 'cs'));
    const cols = sen ? [
      { title: '#', dataIndex: 'n', width: 72, render: (v) => html`<span className="num muted nw">${v}</span>` },
      { title: '评论', dataIndex: 'content', render: (v, r) => html`<div className="cell-2"><div className="ell sm" title=${v}>${v || html`<span className="muted">（正文为空）</span>`}</div>
        <div className="d ell">${[r.scenic_name, senCh(r.channel), r.images ? `${r.images} 张图` : ''].filter(Boolean).join(' · ')}</div></div>` },
      { title: '结果', dataIndex: 'sentiment', width: 170, render: (v, r) => (r.kind === 'failed' ? stTag('red', '失败')
        : r.discard && r.discard !== '正常标注' && !v ? html`<${Tag} size="small" color="grey">剔除 · ${r.discard}<//>`
        : r.discard && r.discard !== '正常标注' ? html`<span><${Tag} size="small" color=${SEN_POL[v] || 'grey'}>${v}<//> <${Tag} size="small" color="grey">${r.discard}<//></span>`
          : html`<span><${Tag} size="small" color=${SEN_POL[v] || 'grey'}>${v || '—'}<//> <span className="muted sm">${r.feedbacks} 个评价点</span></span>`) },
      { title: '说明', dataIndex: 'flags', render: (v, r) => html`<div className="ell sm" style=${{ color: r.error ? '#c62828' : r.needs_review ? '#9a5b00' : undefined }} title=${r.error || (v || []).join('；')}>${r.error || (v || []).join('；') || '—'}</div>` },
      { title: '用时', dataIndex: 'elapsed', width: 60, align: 'right', render: (v) => html`<span className="num sm">${v != null ? v + 's' : ''}</span>` },
    ] : img ? [
      { title: '#', dataIndex: 'n', width: 72, render: (v) => html`<span className="num muted nw">${v}</span>` },
      { title: '图片', dataIndex: 'image_url', width: 74, render: (v, r) => lbThumb(v, r.mask_regions) },
      { title: '来源景区', dataIndex: 'scenic_name', render: (v, r) => html`<div className="cell-2"><div className="t ell">${v || '—'}</div><div className="d ell">${r.poi_name || ''}</div></div>` },
      { title: '结果', dataIndex: 'result', width: 200, render: (v, r) => (r.kind === 'fail' ? stTag('red', '失败')
        : html`<div className="cell-2"><div className="ell">${lbResultTag(r)} ${r.result_type === 'match' ? v : ''}</div><div className="d">${lbConsist(r.consistent)}</div></div>`) },
      { title: '说明', dataIndex: 'flags', render: (v, r) => html`<div className="ell sm" style=${{ color: r.error ? '#c62828' : r.needs_review ? '#9a5b00' : undefined }} title=${r.error || v.join('；')}>${r.error || v.join('；') || (r.calls > 1 ? `重写 ${r.calls - 1} 次后通过` : '—')}</div>` },
      { title: '用时', dataIndex: 'elapsed', width: 60, align: 'right', render: (v) => html`<span className="num sm">${v != null ? v + 's' : ''}</span>` },
    ] : [
      { title: '#', dataIndex: 'n', width: 72, render: (v) => html`<span className="num muted nw">${v}</span>` },
      { title: '样本', dataIndex: 'kind', width: 110, render: (v, r) => { const [c, tx] = CS_KIND[v] || ['grey', v]; const sf = r.self_fix;
        const tried = sf ? [`自检自修：调用模型 ${sf.calls} 次`, ...sf.actions, ...(sf.self_check || []).map((x) => '模型自查：' + x)] : [];
        return r.needs_review ? whyTip(stTag('amber', '需复核'), '样本要复核：生成的对话没完全照设定 / 资料来' + (sf ? '（自修后仍没过）' : ''), [...r.flags, ...tried])
          : sf && sf.status === 'fixed' ? whyTip(stTag('green', '自修通过'), '质检没过，自检自修后通过', [...sf.before.map((x) => '修前：' + x), ...tried])
          : r.error ? whyTip(stTag(c, tx), tx + '的原因', [r.error]) : stTag(c, tx); } },
      { title: '思维链', dataIndex: 'cot', width: 96, render: (v, r) => { if (!v) return html`<span className="muted sm">—</span>`;
        const redo = r.cot_attempts > 1 ? [`模型带着校验问题自修了 ${r.cot_attempts - 1} 次`] : [];
        const fixed = r.cot_fixed.map((x) => '程序改对：' + x);
        const self = v === 'ok' && (redo.length || fixed.length);
        return whyTip(stTag({ ok: 'green', review: 'amber', failed: 'red' }[v] || 'grey', self ? '自修通过' : { ok: '通过', review: '需复核', failed: '失败' }[v] || v),
          v === 'failed' ? '思维链没写出来' : v === 'ok' ? '思维链校验没过，自修后通过' : '思维链（感知 + 推理标注）要复核：自修后仍没过的校验',
          v === 'ok' ? [...fixed, ...redo] : [...(r.cot_problems.length ? r.cot_problems : r.cot_n ? [`有 ${r.cot_n} 处没过校验（详情点这一行看）`] : []), ...fixed, ...redo]); } },
      { title: '景区 / 资料', dataIndex: 'scenic_name', render: (v, r) => html`<div className="cell-2"><div className="t ell">${v || '—'}</div>
          <div className="d ell">${r.attraction_name && r.attraction_name !== v ? r.attraction_name + ' · ' : ''}${r.intent || ''}${r.variant > 1 ? ` · 第 ${r.variant} 版` : ''}</div></div>` },
      { title: '生成结果', dataIndex: 'session_id', width: 220, render: (v, r) => html`<div className="cell-2"><div className="num sm ell">${v || '—'}</div><div className="d ell">${r.turns ? r.turns + ' 条消息' : (r.summary || '')}</div></div>` },
      { title: '说明', dataIndex: 'flags', render: (v, r) => { const all = r.error ? [r.error] : [...v, ...(r.cot === 'ok' ? [] : r.cot_problems.map((x) => '思维链：' + x))];
        return html`<div className="ell sm" style=${{ color: r.error ? '#c62828' : r.needs_review || r.cot === 'review' ? '#9a5b00' : undefined }} title=${all.join('\n')}>${all.join('；') || '—'}</div>`; } },
      { title: '用时', dataIndex: 'elapsed', width: 60, align: 'right', render: (v) => html`<span className="num sm">${v != null ? v + 's' : ''}</span>` },
    ];
    const toResults = () => go('label', { ds: t.dataset, view: 'results', ...(img || sen ? {} : { run_id: s.run_id || '' }) });
    const running = t.status === 'running';
    const last = (t.log || []).length ? t.log[t.log.length - 1].replace(/^\d\d:\d\d:\d\d /, '') : '';
    return html`<div className="page">
      <div className="card lt-hero" style=${{ flex: 'none' }}>
        <div className="lt-top">
          <a className="lt-back" onClick=${onBack}><${Ic.IconArrowLeft} /> 标注任务</a>
          <h3><span className="muted num">#${t.id}</span> ${t.name}</h3>${ltTag(t.status)}
          <span className="muted sm ell">${LT_NAME[t.dataset]} · ${LT_ACT[t.action]}</span>
          <${Help} title="任务参数" text=${[
            ...params.map(([k, v]) => `${LT_PARAM[k]}：${ltVal(k, v)}`),
            ...(s.plan ? [`自动配置：每版 ${fmt(s.plan.units)} 个生成单元，开始前已生成 ${fmt(s.plan.done_before)}；${(s.plan.passes || []).map((x, i) =>
              `第 ${i + 1} 轮 ${p.mode === 'rewrite' && t.dataset === 'cs' ? `取 ${fmt(x.limit)} 通 × ${x.variants} 版` : `最多 ${x.variants} 版、${fmt(x.limit)} 条`}`).join('；') || '—'}`] : []),
            `创建 ${(t.created_at || '').slice(5, 16) || '—'}${t.created_by ? ' · ' + t.created_by : ''}${t.started_at ? ' · 开始 ' + t.started_at.slice(5, 16) : ''}${t.finished_at ? ' → 结束 ' + t.finished_at.slice(5, 16) : ''}`]} />
          <span className="grow"></span>
          <${Button} icon=${html`<${Ic.IconArticle} />`} onClick=${toResults}>${img || sen ? '看标注结果' : '看本任务的标注结果'}<//>
          <${LtOps} t=${t} size="default" onChanged=${(r) => { if (r && r.deleted != null) onBack(); else refresh(); }} />
        </div>
        <div className="lt-prog">
          <div className="lt-steps">${d.stages.map(([k, n], i) => html`<div key=${k} className=${'lt-step ' + stepCls(i)}><b>${stepCls(i) === 'done' ? '✓' : i + 1}</b>${n}</div>`)}</div>
          <div className="lt-bar">
            ${t.total ? html`<${Progress} percent=${pct(t.done, t.total)} showInfo=${false} stroke=${t.status === 'done' ? '#2e9e57' : '#6c4dff'} style=${{ height: 10, margin: 0 }} />
              <span className="num"><b>${fmt(t.done)}</b> / ${fmt(t.total)} · ${pct(Math.min(t.done, t.total), t.total)}%${t.table && t.table.pending
                ? html` · <span style=${{ color: '#9a5b00' }}>待标注 ${fmt(t.table.pending)}</span>` : ''}</span>
              ${t.table && t.table.target && html`<${Help} title="条数从标注表里数" text=${['进度 = 标注表里本任务现在还在的条数（按本任务的批次数，每 2 秒刷新）',
                '边标边审：标注结果里删了，进度就退回去；任务在跑会接着标补满，跑完了点「补满」',
                t.action === 'generate' ? '生成任务数的是样本表里还在的样本' : t.dataset === 'sen' ? 'SEN 数的是思维链表里的（失败的不写，不算）' : 'IMG 数的是标注结果表里的（失败的不写，不算）']} />`}`
              : html`<span className="muted sm">${running ? html`<${Spin} size="small" /> 准备中…` : t.status === 'queued' ? (t.wait === 'same_ds' ? '排队中：等同数据集的任务跑完' : '排队中：等空位') : t.status === 'created' ? '还没开始' : ''}</span>`}
          </div>
          ${running && last && html`<div className="lt-last muted sm ell" title=${last}>最新：${last}</div>`}
        </div>
        <div className="lt-tiles">${chips}</div>
        ${t.action !== 'fill' && t.action !== 'fix' && !sen && html`<${WatermarkLine} ds=${img ? 'img_label' : t.dataset === 'cs' ? (p.mode === 'expand' ? 'cs_expand' : 'cs_rewrite') : t.dataset === 'ge' ? 'guide_eval' : 'guide_narr'} tick=${t.status} />`}
        ${t.error && html`<${Notice} title=${t.status === 'failed' ? '任务失败' : '出过错'} err=${t.error} style=${{ marginTop: 10 }} />`}
      </div>
      <div className="row2 lt-row fill">
        <${Card} title="处理记录" sub=${`最近 ${fmt(d.total_items)} 条`} note=${(d.items_note ? d.items_note + '；' : '') + '点一行看提示词和模型返回'} bodyClass="flush">
          <div className="fill" ref=${box}>${h > 0 && html`<${Table} size="middle" columns=${cols} dataSource=${d.items || []} rowKey="n" pagination=${false}
            scroll=${{ y: h - 41 }} empty=${html`<${Empty} description=${d.items_note ? '服务重启过，之前的明细看不到；结果在「标注结果」里' : '还没有处理记录'} />`} onRow=${(r) => ({ onClick: () => setCur(r.n), style: { cursor: 'pointer' } })} />`}</div>
        <//>
        <${LogBox} lines=${t.log} live=${t.status === 'running'} title=${`任务 #${t.id} 日志`} style=${{ minHeight: 0 }} />
      </div>
      ${sen ? html`<${SenItemSheet} url=${`/api/lt/tasks/${t.id}/item`} n=${cur} onClose=${() => setCur(0)} />`
        : img ? html`<${LbRunSheet} url=${`/api/lt/tasks/${t.id}/item`} n=${cur} onClose=${() => setCur(0)} />`
        : html`<${CsItemSheet} url=${`/api/lt/tasks/${t.id}/item`} n=${cur} onClose=${() => setCur(0)} />`}
    </div>`;
  }

  /** 新建标注任务：CS / GE / NAR 可以一次勾几个，各填生成条数（几通 / 几版自动配置），建好排队依次跑；IMG 直接标注；SEN 读评论表标注并写回 */
  function LtCreate({ ds, meta, cities, onClose, onDone, edit }) {
    const gen = LT_GEN.includes(ds);
    // 编辑：表单按这个任务现在的参数填；新建：按上次用的参数填
    const saved = edit ? { [`${edit.dataset}:${edit.action}`]: edit.params || {} } : (meta && meta.params) || {};
    const [tab, setTab] = useState(edit && edit.action === 'fill' ? 'fill' : 'generate');
    const [rows, setRows] = useState(() => Object.fromEntries(LT_GEN.map((k) => {
      const x = saved[`${k}:generate`] || {};
      return [k, { ...LT_GEN_DEF, ...(x.count ? { count: x.count } : {}), mode: x.mode || 'rewrite', topics: ltSplit(x.topics), kb: ltSplit(x.kb), on: k === ds }];
    })));
    const [com, setCom] = useState(() => {
      const x = saved[`${gen ? ds : 'cs'}:generate`] || {};
      return { ...LT_COM_DEF, ...Object.fromEntries(Object.keys(LT_COM_DEF).filter((k) => x[k] != null).map((k) => [k, x[k]])), grade: ltSplit(x.grade), data_dir: x.data_dir || (meta && meta.data_dir) || '' };
    });
    const [fill, setFill] = useState(() => ({ ...LT_FILL_DEF, ...(saved[`${ds}:fill`] || {}) }));
    const [im, setIm] = useState(() => ({ ...LB_DEF, ...(saved['img:label'] || {}) }));
    const [sn, setSn] = useState(() => ({ ...SEN_DEF, ...(saved['sen:label'] || {}) }));
    const setS = (f) => (v) => setSn((o) => ({ ...o, [f]: v }));
    // 范围下拉里每项的条数：按当前筛选现数（改筛选后 0.5 秒再数），不调模型
    const [scn, setScn] = useState(null);
    const scopeKey = ds === 'sen' ? [sn.scenic, sn.channel, sn.date_from, sn.date_to].join('|') : '';
    useEffect(() => {
      if (ds !== 'sen') return undefined;
      setScn(null);
      const t = setTimeout(() => post('/api/lt/sen/scopes', { params: { scenic: sn.scenic, channel: sn.channel, date_from: sn.date_from, date_to: sn.date_to } })
        .then((r) => setScn(r.counts)).catch(() => setScn({})), 500);
      return () => clearTimeout(t);
    }, [scopeKey]); // eslint-disable-line
    const scopeNames = (meta && meta.sen_scopes) || SEN_SCOPE, scopeDesc = (meta && meta.sen_scope_desc) || SEN_SCOPE_DESC;
    const scopeCnt = (k) => { const c = scn && scn[k]; if (!scn) return '…'; if (!c) return ''; return k === 'review' || k === 'redo' ? `客户的 ${fmt(c.available - c.labeled_before)} · 工作台已标 ${fmt(c.labeled_before)}` : `${fmt(c.available)} 条`; };
    const scopeOpts = Object.entries(scopeNames).map(([value, name]) => ({ value, name,
      label: html`<div className="opt2"><div className="t"><span>${name}</span><span className="n num">${scopeCnt(value)}</span></div><div className="d">${scopeDesc[value] || ''}</div></div>` }));
    const [name, setName] = useState(edit ? edit.name || '' : '');
    const [pv, setPv] = useState({});
    const [busy, setBusy] = useState(false);
    const setRow = (k, f) => (v) => setRows((o) => ({ ...o, [k]: { ...o[k], [f]: v } }));
    const setC = (f) => (v) => setCom((o) => ({ ...o, [f]: v }));
    const setF = (f) => (v) => setFill((o) => ({ ...o, [f]: v }));
    const setI = (f) => (v) => setIm((o) => ({ ...o, [f]: v }));
    const picked = LT_GEN.filter((k) => rows[k].on);
    const genParams = (k) => ({ ...com, grade: com.grade.join(','), count: rows[k].count, ...(k === 'cs' ? { mode: rows.cs.mode, topics: rows.cs.topics.join(',') } : { kb: rows[k].kb.join(',') }) });
    const tasks = () => (ds === 'img' ? [{ ds: 'img', action: 'label', params: im, name }] : ds === 'sen' ? [{ ds: 'sen', action: 'label', params: sn, name }]
      : tab === 'fill' ? [{ ds, action: 'fill', params: fill, name }]
        : picked.map((k) => ({ ds: k, action: 'generate', params: genParams(k), name: picked.length === 1 ? name : '' })));
    const preview = async () => {
      setBusy(true);
      const out = {};
      for (const x of tasks()) {
        try { out[x.ds] = await post('/api/lt/preview', x); } catch (e) { out[x.ds] = { error: e.message }; }
      }
      setPv(out); setBusy(false);
    };
    const save = async (start) => {
      const x = tasks()[0];
      if (!x) return;
      setBusy(true);
      try {
        await patch(`/api/lt/tasks/${edit.id}`, { name, params: x.params });
        if (start) await post(`/api/lt/tasks/${edit.id}/start`);
        say.ok(`任务 #${edit.id} 已修改`, start ? '已按新参数排队接着跑（本任务标过的不重标）' : edit.status === 'queued' ? '还在排队，轮到时按新参数跑' : `点「${edit.status === 'created' ? '开始' : '继续'}」按新参数跑`);
        onDone(edit.id);
      } catch (e) { say.err(e, '修改没成功'); }
      setBusy(false);
    };
    const submit = async (start) => {
      const list = tasks();
      if (!list.length) { say.warn('还没选数据集', '至少勾一个要建任务的数据集'); return; }
      setBusy(true);
      try {
        const r = await post('/api/lt/tasks', { tasks: list, start });
        say.ok(`已建 ${r.items.length} 个任务`, start ? '在后台排队依次跑，进度看任务列表' : '还没开始，在任务列表里点「开始」');
        onDone(r.items.length === 1 ? r.items[0].id : 0);
      } catch (e) { say.err(e, '建任务失败'); }
      setBusy(false);
    };
    const units = (k, x) => (x.error ? html`<span className="lb-bad sm">${x.error}</span>`
      : html`<span className="muted sm">每版可生成 <b>${fmt(x.usable ?? x.pairs ?? x.units)}</b> 条${(meta && meta.gen_caps) ? `，最多 ${fmt((x.usable ?? x.pairs ?? x.units) * meta.gen_caps[k === 'cs' ? rows.cs.mode : k === 'ge' ? 'guide_eval' : 'guide_narr'])} 条` : ''}${(x.scenics != null) ? ` · ${fmt(x.scenics)} 个景区` : ''}</span>`);
    const genRow = (k) => html`<div key=${k} className="lt-gen-row">
      <${Checkbox} checked=${rows[k].on} disabled=${!!edit} onChange=${(e) => setRow(k, 'on')(e.target.checked)}><b>${LT_NAME[k]}</b><//>
      <${InputNumber} hideButtons value=${rows[k].count} onChange=${setRow(k, 'count')} min=${1} style=${{ width: 120 }} suffix="条" disabled=${!rows[k].on} />
      ${k === 'cs' ? html`<${Select} value=${rows.cs.mode} onChange=${setRow('cs', 'mode')} style=${{ width: 150 }} disabled=${!rows.cs.on}
          optionList=${Object.entries(LT_CS_MODE).map(([value, label]) => ({ value, label }))} />
        ${rows.cs.mode === 'expand' && html`<${Select} value=${rows.cs.topics} onChange=${setRow('cs', 'topics')} multiple maxTagCount=${1} placeholder="全部主题" style=${{ flex: 1, minWidth: 160 }} optionList=${CS_TOPICS} showClear disabled=${!rows.cs.on} />`}`
        : html`<${Select} value=${rows[k].kb} onChange=${setRow(k, 'kb')} multiple maxTagCount=${2} placeholder="全部知识来源" style=${{ flex: 1, minWidth: 160 }} optionList=${GD_KB} showClear disabled=${!rows[k].on} />`}
      ${pv[k] && units(k, pv[k])}
    </div>`;
    const ipv = pv.img, spv = pv.sen;
    const kind = gen ? (tab === 'fill' ? LT_NAME[ds] : edit ? `${LT_NAME[ds]} · 生成 + 思维链` : '生成训练数据 + 思维链') : LT_NAME[ds];
    const how = ds === 'sen' ? ['每条评论看图（前 4 张）+ 文字，标实体、评价点（维度 + 极性 + 关键词 + 归因）和整体情感', '写多模态思维链，程序校验；没过带着问题重写', '通过写回 flag 4，需复核写回 flag 6；调用失败的不写回，下次再跑']
      : ds === 'img' ? ['按《标注规则 T1》看图盲选景点，写感知 + 推理 + 结果', '已标过的图跳过（断点水印），不重复调模型']
      : tab === 'fill' ? ['库里已生成、还没有思维链的样本补写思维链（感知 + 五步推理 + 结果）', '样本本身不动']
      : ['只填条数：取几通、每份资料几版自动配置，到条数就停', '每条生成后接着写思维链，失败的最后统一补写', '勾几个建几个任务，后台排队依次跑'];
    const tips = edit ? ['改完按新参数接着跑；数据集和任务类型不能改', '本任务已经标过的不会重标，「本次最多」按标注表里本任务已有的条数接着补', ...how] : how;
    return html`<${Modal} title=${ttl(edit ? `编辑任务 #${edit.id} · ${kind}` : `新建标注任务 · ${kind}`, tips)} visible=${true} onCancel=${onClose} width=${820}
      footer=${html`<div style=${{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <${Button} onClick=${preview} loading=${busy} icon=${html`<${Ic.IconSearch} />`} disabled=${tab === 'fill' && gen}>预估（不调模型）<//>
        <span style=${{ flex: 1 }}></span>
        ${edit ? html`<${Button} onClick=${() => save(false)} disabled=${busy}>保存<//>
          ${edit.status !== 'queued' && html`<${Button} theme="solid" onClick=${() => save(true)} loading=${busy} icon=${html`<${Ic.IconPlay} />`}>保存并${edit.status === 'created' ? '开始' : '继续'}<//>`}`
        : html`<${Button} onClick=${() => submit(false)} disabled=${busy}>只创建<//>
        <${Button} theme="solid" onClick=${() => submit(true)} loading=${busy} icon=${html`<${Ic.IconPlay} />`}>创建并开始<//>`}</div>`}>
      <div className="form">
        ${gen && html`<${Field} label="任务类型"><${RadioGroup} type="button" value=${tab} disabled=${!!edit} onChange=${(e) => setTab(e.target.value)}>
          <${Radio} value="generate">生成 + 思维链<//><${Radio} value="fill">给已有数据补写 / 复查思维链<//><//><//>`}
        ${ds === 'sen' ? html`
          <${Field} label="评论表" help=${['直接读这张表', '结果写回同一行的 AI 结果列：情感、维度、实体、关键词、归集关键字、归因、label_review_flag']}><span className="num sm">${(meta && meta.sen_table) || ''}</span><//>
          <${Field} label="范围" help=${[scopeDesc[sn.scope], 'flag 4 / 6 是评论表自己的字段，客户 AI 标的和工作台写回的都是 4 / 6；工作台标过哪条靠思维链表区分（每条都记了评论和任务批次）',
            '条数按当前筛选数；人工复核过的（flag 1 / 2 / 3 / 5）永远不选、不改']}>
            <${Select} value=${sn.scope} onChange=${setS('scope')} style=${{ width: 280 }} optionList=${scopeOpts} renderSelectedItem=${(o) => o.name}
              dropdownMatchSelectWidth=${false} dropdownClassName="opt2-dd" />
            <span className="muted sm num">${scopeCnt(sn.scope)}</span>
          <//>
          <${Field} label="筛选">
            <${Input} value=${sn.scenic} onChange=${setS('scenic')} placeholder="景区 ID 或名称（空 = 全部）" style=${{ width: 200 }} showClear />
            <${Select} multiple maxTagCount=${3} showRestTagsPopover value=${ltSplit(sn.channel)} onChange=${(v) => setSn((o) => ({ ...o, channel: (v || []).join(',') }))}
              placeholder="全部渠道（可多选）" style=${{ width: 300 }} showClear filter
              optionList=${Object.entries((meta && meta.sen_channels) || SEN_CHANNELS).map(([value, label]) => ({ value, label, title: value }))} />
            <${DatePicker} type="dateRange" density="compact" style=${{ width: 250 }} placeholder=${['发布日期起', '止']}
              value=${sn.date_from && sn.date_to ? [parseYmd(sn.date_from.replace(/-/g, '')), parseYmd(sn.date_to.replace(/-/g, ''))] : undefined}
              onChange=${(d) => setSn((o) => ({ ...o, date_from: d && d[0] ? senDay(d[0]) : '', date_to: d && d[1] ? senDay(d[1]) : '' }))} />
          <//>
          <${Field} label="数量" help=${['本次最多：0 = 全部', '质检没过带着问题重写几次']}>
            <span className="lbl">本次最多</span><${InputNumber} hideButtons value=${sn.limit} onChange=${setS('limit')} min=${0} style=${{ width: 100 }} suffix="条" />
            <span className="lbl">并发</span><${InputNumber} hideButtons value=${sn.workers} onChange=${setS('workers')} min=${1} max=${32} style=${{ width: 70 }} />
            <span className="lbl">质检没过重写</span><${InputNumber} hideButtons value=${sn.retry} onChange=${setS('retry')} min=${0} max=${3} style=${{ width: 70 }} suffix="次" />
          <//>
          <${Field} label="调用模型" help="评论带图时要看图，需支持图片输入；空 = 默认看图模型"><${Input} value=${sn.ai_model} onChange=${setS('ai_model')} placeholder=${meta ? `空 = ${meta.vision_model || ''}` : ''} style=${{ flex: 1 }} showClear /><//>
          <${Field} label="已标过的" help=${sn.scope === 'discarded' ? '这个范围就是重标工作台按旧口径标过的，不看这个选项'
              : ['默认不勾：工作台之前（任何任务）标过的跳过、沿用已有结果，不重复调模型；勾上就重新调模型，覆盖之前的结果',
                '「标过」= 工作台的思维链表里有这条评论（不管哪个任务标的、什么版本的提示词）', '客户自己的 AI 标的（flag 4 / 6、没有工作台思维链）不算标过，照常按范围重标',
                '跳过的不占「本次最多」的名额；评论表里结果丢了（flag 回到 0）的，按已有结果直接写回，不调模型', '口径改了要重标：勾上「也重标」，或用「按旧口径剔除的重标」范围']}>
            <${Checkbox} checked=${sn.scope === 'discarded' || !!sn.relabel} disabled=${sn.scope === 'discarded'} onChange=${(e) => setS('relabel')(e.target.checked)}>也重标<//>
          <//>
          ${spv && (spv.error ? html`<${Notice} title="预估失败" err=${spv.error} style=${{ gridColumn: '1 / -1' }} />`
            : html`<div className="cs-pv" style=${{ gridColumn: '1 / -1' }}><div className="hd2">预估：符合条件 <b>${fmt(spv.available)}</b> 条${spv.labeled_before
              ? html`：客户的 <b>${fmt(spv.available - spv.labeled_before)}</b> 条 + 工作台之前已标的 <b>${fmt(spv.labeled_before)}</b> 条（${spv.skip_history ? '跳过、沿用' : '也重标'}）` : ''}，本次标 <b>${fmt(spv.planned)}</b> 条</div></div>`)}`
        : gen && tab === 'generate' ? html`
          <${Field} label="数据集 / 条数"><div style=${{ flex: 1 }}>${LT_GEN.map(genRow)}</div><//>
          <${Field} label="景区范围">
            <${CitySelect} value=${com.scenic_city} onChange=${setC('scenic_city')} cities=${cities} style=${{ width: 130 }} />
            <${Select} value=${com.grade} onChange=${setC('grade')} multiple placeholder="全部等级" style=${{ width: 140 }} optionList=${CS_GRADES} showClear />
            <${Input} value=${com.scenic} onChange=${setC('scenic')} placeholder="景区ID 或名称，逗号分隔（空 = 全部）" style=${{ flex: 1, minWidth: 160 }} showClear />
            <${Checkbox} checked=${com.only_approved} onChange=${(e) => setC('only_approved')(e.target.checked)}>只要已审核<//>
          <//>
          <${Field} label="资料目录" help="服务所在电脑上的目录：客服对话包（含 dwd.dwd_cus_service_dialogue_df.csv）、讲解包等"><${Input} value=${com.data_dir} onChange=${setC('data_dir')} style=${{ flex: 1 }}
            placeholder=${(meta && meta.data_dir_default) ? `空 = 仓库自带：${meta.data_dir_default}` : ''} /><//>
          <${Field} label="调用模型">
            <${Input} value=${com.ai_model} onChange=${setC('ai_model')} placeholder=${meta ? `空 = 设置页的 ${meta.default_model || ''}` : ''} style=${{ flex: 1, minWidth: 180 }} showClear />
            <span className="lbl">并发</span><${InputNumber} hideButtons value=${com.workers} onChange=${setC('workers')} min=${1} max=${128} style=${{ width: 80 }} />
          <//>` : gen ? html`
          <${Field} label="范围" help="本次最多：0 = 全部">
            ${ds === 'cs' && html`<${Select} value=${fill.method} onChange=${setF('method')} style=${{ width: 160 }}
              optionList=${[{ value: '', label: '改写 + 扩展' }, ...Object.entries(LT_CS_MODE).map(([value, label]) => ({ value, label }))]} />`}
            <span className="lbl">本次最多</span><${InputNumber} hideButtons value=${fill.limit} onChange=${setF('limit')} min=${0} style=${{ width: 110 }} suffix="条" />
            <span className="lbl">并发</span><${InputNumber} hideButtons value=${fill.workers} onChange=${setF('workers')} min=${1} max=${64} style=${{ width: 80 }} />
          <//>
          <${Field} label="选项">
            <${Checkbox} checked=${fill.recheck} onChange=${(e) => setF('recheck')(e.target.checked)}>按当前标注口径复查 <${Help} text="已有思维链、但不符合当前标注口径的，也重写" /><//>
          <//>
          <${Field} label="调用模型"><${Input} value=${fill.ai_model} onChange=${setF('ai_model')} placeholder=${meta ? `空 = 设置页的 ${meta.default_model || ''}` : ''} style=${{ flex: 1 }} showClear /><//>
` : html`
          <${Field} label="图片来源">
            <${Select} value=${im.file} onChange=${setI('file')} style=${{ width: 260 }}
              optionList=${[{ value: '', label: 'MySQL 交付图片（已审核景区）' }, ...((meta && meta.files) || []).map((f) => ({ value: f, label: `交付文件 ${f}` }))]} />
            <${CitySelect} value=${im.city} onChange=${setI('city')} cities=${cities} style=${{ width: 130 }} />
            <${Input} value=${im.scenic} onChange=${setI('scenic')} placeholder="景区ID 或名称，逗号分隔" style=${{ flex: 1, minWidth: 150 }} showClear />
          <//>
          <${Field} label="数量" help=${['每个 POI 最多几张图、每张几版', '本次最多：0 = 全部']}>
            <span className="lbl">每个 POI 最多</span><${InputNumber} hideButtons value=${im.per_poi} onChange=${setI('per_poi')} min=${0} style=${{ width: 80 }} suffix="张" />
            <span className="lbl">每张</span><${InputNumber} hideButtons value=${im.variants} onChange=${setI('variants')} min=${1} max=${10} style=${{ width: 76 }} suffix="版" />
            <span className="lbl">本次最多</span><${InputNumber} hideButtons value=${im.limit} onChange=${setI('limit')} min=${0} style=${{ width: 100 }} suffix="条" />
            <span className="lbl">并发</span><${InputNumber} hideButtons value=${im.workers} onChange=${setI('workers')} min=${1} max=${64} style=${{ width: 70 }} />
          <//>
          <${Field} label="调用模型" help=${['需支持图片输入；空 = 默认看图模型', '质检没过带着问题重写几次']}>
            <${Input} value=${im.ai_model} onChange=${setI('ai_model')} placeholder=${meta ? `空 = ${meta.vision_model || ''}` : ''} style=${{ flex: 1, minWidth: 180 }} showClear />
            <span className="lbl">质检没过重写</span><${InputNumber} hideButtons value=${im.retry} onChange=${setI('retry')} min=${0} max=${3} style=${{ width: 70 }} suffix="次" />
          <//>
          ${ipv && (ipv.error ? html`<${Notice} title="预估失败" err=${ipv.error} />` : html`<div className="cs-pv"><div className="hd2">预估：<b>${fmt(ipv.images)}</b> 张图（${fmt(ipv.pois)} 个 POI、${fmt(ipv.scenics)} 个景区），
            计划 <b>${fmt(ipv.planned)}</b> 条，已标 <b>${fmt(ipv.done)}</b>，还剩 <b>${fmt(ipv.left)}</b>；本次 <b>${fmt(im.limit ? Math.min(im.limit, ipv.left) : ipv.left)}</b> 条</div></div>`)}`}
        ${(!gen || tab === 'fill' || picked.length <= 1) && html`<${Field} label="任务名称" help="空 = 自动起名（数据集 · 条数 · 时间）"><${Input} value=${name} onChange=${setName} style=${{ flex: 1 }} /><//>`}
      </div>
    <//>`;
  }

  /** 清理：标注结果（需复核的 / 全部；CS 可只清改写或扩展）或运行记录 */
  function LtClear({ ds, scope, onClose, onDone }) {
    const [methods, setMethods] = useState(['rewrite', 'expand']);
    const [n, setN] = useState(null);
    const [busy, setBusy] = useState(false);
    const runs = scope === 'runs';
    useEffect(() => {
      setN(null);
      if (!runs) api(`/api/lt/clear/count?${qs({ ds, scope, methods: ds === 'cs' ? methods.join(',') : '' })}`).then((r) => setN(r.count)).catch((e) => setN(e.message));
    }, [ds, scope, methods.join(',')]); // eslint-disable-line
    const what = runs ? '运行记录' : { review: ds === 'img' ? '需复核的标注' : ds === 'sen' ? '工作台 AI 需复核的（flag 6）' : '需复核的（样本或思维链需复核）', legacy: '需按 T1 边界重标的标注', all: ds === 'sen' ? '工作台的全部 AI 标注（flag 4、6）' : '全部标注结果' }[scope];
    const pts = runs ? [['del', '删掉不在跑、不在排队的任务记录：参数、进度、日志、处理明细'], ['keep', '标注结果不动']]
      : ds === 'sen' ? [['del', '工作台标过的这些评论：AI 结果列和 flag 还原成标注前的原值（客户原有的标注回来），思维链删掉'], ['keep', '没有工作台思维链的（客户自己的 AI 标的 4 / 6）不动；人工复核过的不动；评论本身不动'], ['redo', '下次跑任务会重新标']]
      : ds === 'img' ? [['del', '从四张表里删掉这些标注，不可恢复'], ['keep', '源图片保留'], ['redo', '下次跑任务会按当前规则重新标这些图']]
        : [['del', '删掉生成的样本和它们的思维链，不可恢复'], ['redo', '同步清断点水印，下次跑任务会重新生成']];
    const ok = async () => {
      setBusy(true);
      try {
        const r = runs ? await post('/api/lt/tasks/clear', { ds }) : await post('/api/lt/clear', { ds, scope, methods: ds === 'cs' ? methods : undefined });
        say.ok(`已删除 ${fmt(r.deleted)} 条`, runs ? '标注结果不受影响' : '已从断点水印去掉，下次跑任务会重新标'); onDone();
      } catch (e) { say.err(e, '清理失败'); }
      setBusy(false);
    };
    const cnt = n == null ? '…' : typeof n === 'number' ? fmt(n) : null;
    return html`<${Modal} title=${`清理 ${LT_NAME[ds]} · ${what}`} visible=${true} onCancel=${onClose} onOk=${ok} okText=${cnt && cnt !== '…' && !runs ? `删除 ${cnt} 条` : '删除'} cancelText="取消"
        className="pts-modal" okButtonProps=${{ type: 'danger', theme: 'solid', loading: busy, disabled: (!runs && methods.length === 0 && ds === 'cs') || n === 0 }} width=${480}>
      ${!runs && html`<div className="clr-count">${cnt == null ? html`<${Notice} title="算不出会删多少" err=${n} />`
        : html`<span>会删除</span><b className="num">${cnt}</b><span>条</span>`}</div>`}
      <${Points} items=${pts} />
      ${ds === 'cs' && !runs && html`<div className="form-note" style=${{ marginTop: 14 }}><span className="muted sm" style=${{ marginRight: 12 }}>清哪种</span>
        ${Object.entries(LT_CS_MODE).map(([k, t]) => html`<${Checkbox} key=${k} checked=${methods.includes(k)} style=${{ marginRight: 16, display: 'inline-flex' }}
          onChange=${(e) => setMethods((o) => (e.target.checked ? [...o, k] : o.filter((x) => x !== k)))}>${t}<//>`)}</div>`}
    <//>`;
  }

  /** SEN 标注结果：整体情感 + 实体 + 评价点（维度 / 极性 / 关键词 / 归因） */
  function SenOutput({ out }) {
    const o = out || {};
    if (o.discard && o.discard !== '正常标注' && !o.sentiment) return html`<div className="sm"><${Tag} color="grey">剔除 · ${o.discard}<//> <span className="muted">不出实体和评价点，写回情感标签「无效」</span></div>`;
    if (o.discard && o.discard !== '正常标注' && !(o.entities || []).length && !(o.feedbacks || []).length) return html`<div className="sm">
      整体情感 <${Tag} size="small" color=${SEN_POL[o.sentiment] || 'grey'}>${o.sentiment}<//> <${Tag} size="small" color="grey">${o.discard}<//> <span className="muted">不移除，没有评价对象，不出实体和评价点</span></div>`;
    return html`<div className="sm">
      <div style=${{ marginBottom: 6 }}>整体情感 <${Tag} size="small" color=${SEN_POL[o.sentiment] || 'grey'}>${o.sentiment || '—'}<//></div>
      <div style=${{ marginBottom: 6 }}>实体 ${(o.entities || []).map((e, i) => html`<${Tag} key=${i} size="small" color="blue" style=${{ marginRight: 4 }}>${e.type}${e.subtype ? ' / ' + e.subtype : ''} · ${e.value}<//>`)}</div>
      <table className="kvt"><thead><tr><th>维度</th><th>极性</th><th>对象</th><th>关键词 → 归集</th><th>核心观点 / 归因</th><th>图证</th></tr></thead><tbody>
        ${(o.feedbacks || []).map((f, i) => html`<tr key=${i}><td>${f.dim1} / ${f.dim2}${f.dim3 ? ' / ' + f.dim3 : ''}</td>
          <td><${Tag} size="small" color=${SEN_POL[f.polarity] || 'grey'}>${f.polarity}<//></td><td>${f.entity || '—'}</td>
          <td><b>${f.keyword}</b> → ${f.keyword_norm}</td><td>${f.opinion}<div className="muted">${f.reason}</div></td><td>${f.image_support}</td></tr>`)}
      </tbody></table></div>`;
  }

  /** SEN 评论原文（不含评论用户信息）、表里原有的标注（和本次对比）、写回评论表的值 */
  const SEN_TABLE_COLS = ['sentiment_label', 'sentiment_score', 'dimension_tags', 'entity_tags', 'keyword_tags'];
  function SenRaw({ std, wb, table }) {
    const raw = (std && std.raw) || {}, hidden = new Set((std && std.raw_hidden) || []);
    const ex = raw.extra_content || {};
    const th = raw.thread || {};
    const cmp = ((std && std.quality && std.quality.checks) || []).find((c) => /原标注/.test(c.rule || ''));
    const had = SEN_TABLE_COLS.some((k) => raw[k] != null && !(Array.isArray(raw[k]) && !raw[k].length));
    const kv = (o, keys) => html`<div className="kv sm" style=${{ gridTemplateColumns: '200px minmax(0, 1fr)' }}>${keys.map((k) => html`<span key=${'k' + k} className="num">${k}</span><div key=${'v' + k} className="num" style=${{ wordBreak: 'break-all' }}>${o[k] == null ? 'NULL' : typeof o[k] === 'object' ? JSON.stringify(o[k]) : String(o[k])}</div>`)}</div>`;
    return html`<div className="sm" style=${{ lineHeight: 1.8 }}>
      <div className="muted">${raw.scenic_name} · ${senCh(raw.channel)} · ${raw.comment_level} · 发布 ${raw.publish_time || '—'}${raw.location ? ' · ' + raw.location : ''} · <span className="num">${raw.comment_uk || (std && std.meta && std.meta.source_record_id) || ''}</span></div>
      ${(th.root || th.parent) && html`<div className="lb-text"><span className="muted sm">上级评论（只作背景）</span><div>${(th.parent || th.root).content}</div></div>`}
      <div className="lb-text"><span className="muted sm">评论正文</span><div>${raw.content || html`<span className="muted">（空）</span>`}</div></div>
      ${(raw.image_list || []).length ? html`<div style=${{ display: 'flex', gap: 6, flexWrap: 'wrap', margin: '6px 0' }}>${raw.image_list.map((u, i) => html`<a key=${i} href=${u} target="_blank" rel="noreferrer"><img className="lb-thumb" src=${u} referrerpolicy="no-referrer" loading="lazy" alt="" /></a>`)}</div>` : ''}
      ${Object.keys(ex).length ? html`<div className="muted">渠道附加：${Object.entries(ex).map(([k, v]) => `${k} ${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' · ')}</div>` : ''}
      <h4>表里原标注 <${Help} text=${['文本已有的 AI 标注：模型以它为起点核对修正', '下面是沿用与改动']} /></h4>
      ${had ? kv(raw, SEN_TABLE_COLS) : html`<div className="muted">表里原来没有标注（按原文从头标注）</div>`}
      ${cmp && html`<div className="lb-text"><${Tag} size="small" color=${cmp.pass ? 'green' : 'amber'}>${cmp.pass ? '整体情感一致' : '整体情感不一致'}<//> <span>${(cmp.note || '').split('；').map((x, i) => html`<div key=${i}>· ${x}</div>`)}</span></div>`}
      <div className="muted">${hidden.size ? `不给模型看：${[...hidden].join('、')}；` : ''}raw 只留评论本身 20 个字段（评论人、渠道附加 extra_content、采集信息不进）</div>
      ${wb && html`<h4>写回 ${table || '评论表'}</h4>${kv(wb, Object.keys(wb))}`}
    </div>`;
  }

  /** SEN 任务处理记录的一条：标准 JSON（感知 + 推理 + 结果）和写回值 */
  function SenItemSheet({ url, n, onClose }) {
    const [d, setD] = useState(null);
    useEffect(() => { setD(null); if (n) api(`${url}/${n}`).then(setD).catch((e) => setD({ error: e.message })); }, [url, n]);
    const std = d && d.std, q = (std && std.quality) || {};
    const steps = (std && std.reasoning && std.reasoning.steps) || [];
    return html`<${SideSheet} visible=${!!n} onCancel=${onClose} closeOnEsc width=${1000} title=${`SEN 评价情感 · 第 ${n} 条`}>
      ${!d ? html`<${Spin} />` : !std ? html`<${Notice} title="这一条没有标注结果" err=${d.error || '模型没有返回可用内容'} />` : html`<div>
        <div className="lb-res"><span className="muted sm">质检</span> <${Tag} size="small" color=${q.needs_review ? 'amber' : 'green'}>${q.needs_review ? '需复核' : '通过'}<//>
          <span className="muted sm">${d.attempts ? `调用 ${d.attempts} 次 · ` : ''}${d.elapsed != null ? d.elapsed + 's' : ''}</span></div>
        ${(q.flags || []).length ? html`<div className="lb-flags">${q.flags.map((x, i) => html`<div key=${i}>· ${x}</div>`)}</div>` : ''}
        <${Tabs} type="line" size="small" defaultActiveKey="cot">
          <${TabPane} tab="思维链" itemKey="cot">
            <h4>① 感知 <span className="muted sm">${(std.perception || []).length} 条</span></h4>
            ${(std.perception || []).length ? html`<div className="lb-feats">${std.perception.map((x) => html`<div key=${x.id}><b className="num muted">${x.id}</b><${Tag} size="small" color="blue">${x.aspect}<//><span>${x.desc}</span></div>`)}</div>`
              : html`<div className="muted sm">没有配图，感知层为空</div>`}
            <h4>② 推理</h4>
            <ol className="lb-steps">${steps.map((x) => html`<li key=${x.no}><b>${x.stage}${x.title ? ' · ' + x.title : ''}</b><span>${x.content}</span></li>`)}</ol>
            <div className="lb-text"><span className="muted sm">小结</span><div>${(std.reasoning || {}).summary || '—'}</div></div>
            <h4>③ 标注结果</h4><${SenOutput} out=${std.output} />
          <//>
          <${TabPane} tab="评论与写回" itemKey="rec"><${SenRaw} std=${std} wb=${d.writeback} table=${d.table} /><//>
          <${TabPane} tab="标准 JSON" itemKey="json"><pre className="log lb-pre">${JSON.stringify(std, null, 2)}</pre><//>
        <//>
      </div>`}
    <//>`;
  }

  /** CS / GE / NAR / SEN 的标注结果：思维链表（标准 JSON：感知 + 五步推理 + 结果 + 质检） */
  function CotSheet({ ds, row, pos, onClose, onPrev, onNext }) {
    const [d, setD] = useState(null);
    useEffect(() => { setD(null); if (row) api(`/api/lt/result?${qs({ ds, id: row.record_id })}`).then(setD).catch((e) => setD({ error: e.message })); }, [ds, row && row.record_id]);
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
    const std = d && d.std, q = (std && std.quality) || {};
    const steps = (std && std.reasoning && std.reasoning.steps) || [];
    return html`<${SideSheet} visible=${!!row} onCancel=${onClose} closeOnEsc width=${1000}
      title=${row ? html`<span>${LT_NAME[ds]} · <span className="num">${row.record_id}</span></span>` : ''}
      footer=${row && html`<div className="td-foot">
        <${Button} icon=${html`<${Ic.IconChevronUp} />`} onClick=${onPrev} disabled=${!pos || pos.i <= 0}>上一条<//>
        <${Button} icon=${html`<${Ic.IconChevronDown} />`} onClick=${onNext} disabled=${!pos || (pos.i >= pos.n - 1 && !pos.more)}>下一条<//>
        <span className="muted sm">${pos ? `第 ${fmt(pos.i + 1)} / ${fmt(pos.total)} 条 · ↑↓ 翻页` : ''}</span>
        <span className="grow"></span>
      </div>`}>
      ${!row ? '' : !d ? html`<${Spin} />` : d.error || !std ? html`<${Notice} title="读不到这条标注结果" err=${d.error || '这条没有思维链（可能刚被删掉），刷新列表再看'} />` : html`<div>
        <div className="lb-res"><span className="muted sm">质检</span> <${Tag} size="small" color=${q.needs_review ? 'amber' : 'green'}>${q.needs_review ? '需复核' : '通过'}<//>
          <span className="sm">${row.summary}</span><span className="grow"></span><span className="muted sm">${(std.meta || {}).model || ''} · ${(std.meta || {}).prompt_version || ''}</span></div>
        ${(q.flags || []).length ? html`<div className="lb-flags">${q.flags.map((x, i) => html`<div key=${i}>· ${x}</div>`)}</div>` : ''}
        <${Tabs} type="line" size="small" defaultActiveKey="cot">
          <${TabPane} tab="思维链" itemKey="cot">
            <h4>① 感知 <span className="muted sm">${(std.perception || []).length} 条</span></h4>
            ${(std.perception || []).length ? html`<div className="lb-feats">${std.perception.map((x) => html`<div key=${x.id}><b className="num muted">${x.id}</b><${Tag} size="small" color="blue">${x.aspect}<//><span>${x.desc}</span></div>`)}</div>`
              : html`<div className="muted sm">本条没有媒体，感知层为空</div>`}
            <h4>② 推理 <${Help} text="观察 → 提取 → 对照 → 排除 → 结论" /></h4>
            <ol className="lb-steps">${steps.map((x) => html`<li key=${x.no}><b>${x.stage}${x.title ? ' · ' + x.title : ''}</b><span>${x.content}</span></li>`)}</ol>
            <div className="lb-text"><span className="muted sm">小结</span><div>${(std.reasoning || {}).summary || '—'}</div></div>
            <h4>③ 标注结果</h4>${ds === 'sen' ? html`<${SenOutput} out=${std.output} />` : html`<pre className="log lb-pre">${JSON.stringify(std.output, null, 2)}</pre>`}
          <//>
          ${ds === 'sen' ? html`<${TabPane} tab="评论与写回" itemKey="rec"><${SenRaw} std=${std} wb=${d.writeback} table=${d.table} /><//>`
            : html`<${TabPane} tab="生成样本" itemKey="rec">${d.record ? html`<${RecordView} rec=${d.record} />` : html`<div className="muted" style=${{ padding: 12 }}>样本表里没有这条（可能已被清理）</div>`}<//>`}
          <${TabPane} tab="标准 JSON" itemKey="json"><pre className="log lb-pre">${JSON.stringify(std, null, 2)}</pre><//>
          <${TabPane} tab="微调样本" itemKey="sft">${d.sft ? html`<pre className="log lb-pre">${JSON.stringify(JSON.parse(d.sft), null, 2)}</pre>`
            : html`<div className="muted" style=${{ padding: 12 }}>需复核的不出微调样本</div>`}<//>
        <//>
      </div>`}
    <//>`;
  }

  /** 标注结果多选删除：勾选（表头勾选 = 已加载的全选）→ 删除所选。删的是正在跑的任务的结果时，后端让那个任务多标同样条数补满。 */
  function useResultDelete(ds, list, keyOf, resetKey, onDone) {
    const [sel, setSel] = useState([]);
    const [busy, setBusy] = useState(false);
    const [open, setOpen] = useState(false);
    const [src, setSrc] = useState(false);   // IMG：连同源图片一起删（每次打开默认不勾）
    const [run, setRun] = useState(null);    // 这个数据集正在跑的任务（有的话删了它标的会补标）
    useEffect(() => setSel([]), [resetKey]);
    const has = new Set(sel);
    const show = () => {
      setSrc(false); setRun(null); setOpen(true);
      api(`/api/lt/tasks?ds=${ds}&limit=20`).then((r) => setRun((r.items || []).find((t) => t.status === 'running') || null)).catch(() => {});
    };
    const doDelete = async () => {
      setBusy(true);
      try {
        const r = await post('/api/lt/results/delete', { ds, ids: sel, with_source: ds === 'img' && src });
        say.ok(`已删除 ${fmt(r.deleted)} 条`, r.message.replace(/^已删 \d+ 条[，；]?/, ''));
        if (r.source) list.reload(); else list.remove((x) => has.has(keyOf(x)));  // 连同源删时其他版本也删了：重新加载
        setSel([]); setOpen(false);
        onDone && onDone(r);
      } catch (e) { say.err(e, '删除失败'); } finally { setBusy(false); }
    };
    const n = fmt(sel.length);
    const what = ds === 'img' ? '标注（候选、图特征、推理步骤）'
      : ds === 'sen' ? '评论的 AI 标注（结果列清空，人工复核过的不动）'
      : '生成样本';
    const items = [
      ['del', html`删除 <b>${n}</b> 条${what}${ds === 'img' || ds === 'sen' ? '' : '及其思维链'}，不可恢复`],
      src ? ['img', html`源图片一并删除，<b>以后不再标注</b>`, 'bad'] : ['redo', '移出断点水印，下次跑任务会重新标'],
      run ? ['run', html`任务 <b>#${run.id}</b> 正在运行：删的如果是它标的，标注表里就少了，任务会接着标补满目标条数`, 'run'] : null,
    ];
    const modal = html`<${Modal} visible=${open} width=${460} title=${`删除 ${n} 条标注结果`} onCancel=${() => !busy && setOpen(false)}
        maskClosable=${!busy} className="del-modal"
        footer=${html`<div className="del-foot"><${Button} onClick=${() => setOpen(false)} disabled=${busy}>取消<//>
          <${Button} type="danger" theme="solid" loading=${busy} onClick=${doDelete}>${src ? '删除标注和源图片' : '删除'}<//></div>`}>
        <${Points} items=${items} />
        ${ds === 'img' && html`<label className=${'del-src' + (src ? ' on' : '')}>
          <${Checkbox} checked=${src} onChange=${(e) => setSrc(e.target.checked)} />
          <div><b>同时删除源图片</b>
            <div className="d">图片库里也删掉，重新采集不会写回；同一张图的其他版本标注一起删除</div></div>
        </label>`}
      <//>`;
    const rowSelection = { selectedRowKeys: sel, onChange: (keys) => setSel(keys || []), fixed: true };
    const bar = sel.length ? html`<span className="sel-bar">
        <b>已选 ${n} 条</b>
        <${Button} theme="borderless" type="tertiary" onClick=${() => setSel([])}>取消选择<//>
        <${Button} type="danger" theme="solid" icon=${html`<${Ic.IconDelete} />`} loading=${busy} onClick=${show}>删除所选<//>
        ${modal}
      </span>` : null;
    return { rowSelection, bar };
  }

  function CotResults({ ds, meta, query, tick }) {
    const f = { ds, review: query.review || '', run_id: query.run_id || '', q: query.q || '', discard: ds === 'sen' ? query.discard || '' : '' };
    const setQ = (patch) => go('label', { ds, view: 'results', review: f.review, run_id: f.run_id, q: f.q, discard: f.discard, ...patch });
    const list = useInfinite('/api/lt/results', { ...f, tick }, 50);
    const [sumTick, setSumTick] = useState(0);
    const [sum] = usePoll(() => api(`/api/lt/results/summary?ds=${ds}`).catch((e) => ({ error: e.message })), 0, [ds, tick, sumTick]);
    const [cur, setCur] = useState(-1);
    const dsel = useResultDelete(ds, list, (x) => x.record_id, `${ds}|${f.review}|${f.run_id}|${f.q}|${f.discard}|${tick}`, () => { setCur(-1); setSumTick((n) => n + 1); });
    const [kw, setKw] = useState(f.q);
    const [rid, setRid] = useState(f.run_id);
    useEffect(() => { setKw(f.q); setRid(f.run_id); setCur(-1); }, [ds, f.q, f.run_id, f.review]);
    const row = cur >= 0 ? list.items[cur] : null;
    const go2 = (i) => { if (i < 0) return; if (i < list.items.length) setCur(i); else if (list.hasMore) { list.loadMore(); say.info('正在加载下一页', '稍后再按一次'); } };
    const filtered = f.review || f.run_id || f.q || f.discard;
    const cols = [
      ds === 'sen'
        ? { title: '评论', dataIndex: 'record_id', width: 300, render: (v, r) => html`<div className="cell-2 clip"><div className="ell sm" title=${r.text}>${r.text || html`<span className="muted">（无文字）</span>`}</div>
            <div className="d ell" title=${v}>${r.where}${r.where ? ' · ' : ''}<span className="num">${v}</span></div></div>` }
        : { title: '记录 ID', dataIndex: 'record_id', width: 230, render: (v) => html`<div className="num sm ell" title=${v}>${v}</div>` },
      { title: '标注结果', dataIndex: 'summary', render: (v, r) => html`<div className="cell-2 clip">
        ${ds === 'sen' ? html`<div className="ell sm" title=${r.dims}><${Tag} size="small" color=${r.lead === '剔除' ? 'grey' : SEN_POL[r.lead] || 'grey'} style=${{ marginRight: 6 }}>${r.lead}<//>${r.dims}</div>`
          : html`<div className="ell sm" title=${v}>${v || '—'}</div>`}
        <div className="d ell" title=${r.conclusion}>${r.conclusion}</div></div>` },
      { title: '感知 / 推理', dataIndex: 'steps', width: 96, render: (v, r) => html`<span className="num sm" style=${{ whiteSpace: 'nowrap' }}>${r.perception} / ${v} 步</span>` },
      { title: '质检', dataIndex: 'needs_review', width: 180, render: (v, r) => html`<div className="cell-2"><div>${tdReview(r, r.problems)}</div>
        ${v && r.problems.length ? html`<div className="d ell" style=${{ color: '#9a5b00' }} title=${r.problems.join('；')}>${r.problems.join('；')}</div>` : ''}</div>` },
      { title: '任务', dataIndex: 'run_id', width: 150, render: (v) => html`<a className="num sm ell" style=${{ display: 'block' }} onClick=${(e) => { e.stopPropagation(); setQ({ run_id: v || '' }); }} title="只看这次任务的">${v || '—'}</a>` },
      { title: '时间', dataIndex: 'updated_at', width: 100, render: tdTime },
    ];
    const s = sum || {};
    return html`<${Card} title="标注结果" className="fill" bodyClass="flush"
        sub=${s.error ? s.error : ds === 'sen' && s.total != null ? `思维链 ${fmt(s.total)} 条（通过 ${fmt(s.ok)}，需复核 ${fmt(s.review)}）· 评论表：${Object.entries(s.flags || {}).map(([k, v]) => `${k} ${fmt(v)}`).join('，')}`
          : s.total != null ? `思维链 ${fmt(s.total)} 条（通过 ${fmt(s.ok)}，需复核 ${fmt(s.review)}）· 生成样本 ${fmt(s.samples)} 条（需复核 ${fmt(s.samples_review)}）${s.no_cot ? ` · 没有思维链 ${fmt(s.no_cot)} 条，可建「补写」任务` : ''}` : ''}
        extra=${dsel.bar || html`<span className="toolbar">
          <${Button} icon=${html`<${Ic.IconRefresh} />`} onClick=${() => list.reload()}>刷新<//>
          <${ExportButton} name=${`${LT_NAME[ds]} · 标注结果`} total=${list.total} sftTotal=${filtered ? null : s.ok} filtered=${filtered} disabled=${!list.total}
            fullFmt="std_jsonl" fullNote=${`一行一条 ai-label/2.0 多模态思维链：${LT_TD[ds] ? '生成样本原文（raw）' : '原始记录（raw）'} + 感知 + 五步推理 + 结果 + 质检`}
            styles=${{ think: 'sft_jsonl', swift: 'swift_jsonl', sharegpt: 'sharegpt_jsonl', alpaca: 'alpaca_jsonl' }}
            urlOf=${(k) => `/api/lt/export?${qs({ ds, fmt: k, review: f.review, run_id: f.run_id, q: f.q, discard: f.discard })}`} />
        </span>`}>
      <div className="td-bar" style=${{ padding: '0 18px 10px' }}>
        <${Select} value=${f.review} onChange=${(v) => setQ({ review: v || '' })} style=${{ width: 120 }}
          optionList=${[{ value: '', label: '全部质检' }, { value: 'ok', label: '质检通过' }, { value: 'review', label: '需复核' }]} />
        ${ds === 'sen' && html`<${Select} value=${f.discard} onChange=${(v) => setQ({ discard: v || '' })} style=${{ width: 170 }}
          optionList=${[{ value: '', label: '全部类别' }, { value: 'any', label: '非正常标注（含剔除）' },
            ...['广告/竞品引流', '纯情绪无实体', '与景区无关', '评论已删除', '只有评分无文字', '多景区串味', '外语评论'].map((x) => ({ value: x, label: x }))]} />`}
        <${Input} value=${kw} onChange=${setKw} onEnterPress=${() => setQ({ q: kw.trim() })} onClear=${() => setQ({ q: '' })} showClear
          placeholder=${ds === 'sen' ? 'comment_uk，回车' : '记录 ID，回车'} prefix=${html`<${Ic.IconSearch} />`} style=${{ width: 220 }} />
        <${Input} value=${rid} onChange=${setRid} onEnterPress=${() => setQ({ run_id: rid.trim() })} onClear=${() => setQ({ run_id: '' })} showClear
          placeholder="任务批次 run_id，回车" style=${{ width: 210 }} />
        ${filtered && html`<a className="sm" onClick=${() => go('label', { ds, view: 'results' })}>清空筛选</a>`}
      </div>
      <${InfiniteTable} list=${list} columns=${cols} rowKey="record_id" unit="条" onRowClick=${(r) => setCur(list.items.indexOf(r))} rowSelection=${dsel.rowSelection}
        rowClassName=${(r) => (row && r.record_id === row.record_id ? 'td-cur' : '')}
        emptyText=${filtered ? '没有符合条件的数据' : '还没有标注结果：切到「标注任务」新建任务'} />
      <${CotSheet} ds=${ds} row=${row} onClose=${() => setCur(-1)} pos=${row ? { i: cur, n: list.items.length, total: list.total, more: list.hasMore } : null}
        onPrev=${() => go2(cur - 1)} onNext=${() => go2(cur + 1)} />
    <//>`;
  }

  /** IMG 的标注结果：四张表按 label_task_id 拼起来看 */
  function ImgResults({ query, cities, meta, tick }) {
    const f = Object.fromEntries(LB_KEYS.map((k) => [k, query[k] || '']));
    const fkey = qs(f);
    const setQ = (patch) => go('label', { ds: 'img', view: 'results', ...f, ...patch });
    const setK = (k) => (v) => setQ({ [k]: v || '' });
    const [kw, setKw] = useState(f.scenic);
    const [sidKw, setSidKw] = useState(f.sid);
    const [cur, setCur] = useState(-1);
    useEffect(() => { setKw(query.scenic || ''); setSidKw(query.sid || ''); setCur(-1); }, [fkey]); // eslint-disable-line
    const [sumTick, setSumTick] = useState(0);
    const [sum] = usePoll(() => api('/api/label/summary').catch(() => null), 0, [tick, sumTick]);
    const list = useInfinite('/api/label/list', { ...f, tick }, 50);
    const dsel = useResultDelete('img', list, (x) => x.id, `${fkey}|${tick}`, () => { setCur(-1); setSumTick((n) => n + 1); });
    const row = cur >= 0 ? list.items[cur] : null;
    const filtered = LB_KEYS.some((k) => f[k]);
    const go2 = (i) => {
      if (i < 0) return;
      if (i < list.items.length) setCur(i);
      else if (list.hasMore) { list.loadMore(); say.info('正在加载下一页', '稍后再按一次'); }
    };
    const cols = [
      { title: '图片', dataIndex: 'image_url', width: 84, render: (v, r) => lbThumb(v, r.mask_regions) },
      { title: '来源景区', dataIndex: 'scenic_name', width: 190, render: (v, r) => html`<div className="cell-2"><div className="t ell">${v || '—'}</div>
        <div className="d ell">${[shortCity(r.city), r.poi_name !== v ? r.poi_name : ''].filter(Boolean).join(' · ')}</div></div>` },
      { title: '标注结果', dataIndex: 'label_result', width: 190, render: (v, r) => html`<div className="cell-2"><div className="ell">${lbResultTag(r)} ${r.label_result_type === 'match' ? v : ''}</div>
        <div className="d">${r.label_result_type === 'match' ? lbConsist(r.is_consistent) : r.precheck_status !== '通过' ? r.precheck_status : r.boundary_type}</div></div>` },
      { title: '3 个候选', dataIndex: 'candidates', width: 260, render: (v) => html`<div className="lb-cc">${v.map((c) => html`<div key=${c.no} className="ell sm">
        <span className=${'d-' + (LB_DEC[c.decision] || 'grey')}>${c.decision === '选中' ? '✓' : c.decision === '排除' ? '✕' : '·'}</span> ${c.no}. ${c.name}${c.role === '来源' ? html` <span className="muted">(来源)</span>` : ''}</div>`)}</div>` },
      { title: '推理描述', dataIndex: 'reasoning_text', render: (v, r) => html`<div className="cell-2"><div className="lb-2l sm" title=${v}>${v || '—'}</div>
        ${r.needs_review && r.flags.length ? html`<div className="d ell" style=${{ color: '#9a5b00' }} title=${r.flags.join('；')}>${r.flags.join('；')}</div>` : ''}</div>` },
      { title: '质检', dataIndex: 'needs_review', width: 74, render: (v, r) => tdReview(r, r.flags) },
      { title: '标注时间', dataIndex: 'labeled_at', width: 100, render: tdTime },
    ];
    const s = sum || {};
    return html`<${Card} title="标注结果" className="fill" bodyClass="flush"
        sub=${list.total != null ? `${filtered ? '符合条件' : '共'} ${fmt(list.total)} 条 · 可出微调样本 ${fmt(s.sft_n)} 条` : ''} note="点一行看图片、候选、图特征、推理链和四张表"
        extra=${dsel.bar || html`<span className="toolbar">
          <${Button} icon=${html`<${Ic.IconRefresh} />`} onClick=${() => list.reload()}>刷新<//>
          <${ExportButton} name="IMG 景点图像识别 · 标注结果" total=${list.total} sftTotal=${filtered ? null : s.sft_n} filtered=${filtered} disabled=${!list.total}
            fullFmt="full_jsonl" fullNote="一行一条：任务 + 三个候选 + 图特征 + 推理步骤四张表拼好（含 ai-label/2.0 全部内容）"
            styles=${{ think: 'sft_jsonl', split: 'sft_split_jsonl', swift: 'sft_swift_jsonl', sharegpt: 'sft_sharegpt_jsonl', alpaca: 'sft_alpaca_jsonl' }}
            urlOf=${(k) => lbExportUrl(f, k)} />
        </span>`}>
      ${s.total != null && html`<div className="lb-sum" style=${{ padding: '0 18px 8px' }}>
        <span>选中 <b>${fmt(s.match_n)}</b>${s.consistent_rate != null ? html`<em>与来源一致 ${s.consistent_rate}%</em>` : ''}</span>
        <span>无法判断 <b>${fmt(s.unsure_n)}</b>${s.unsure_rate != null ? html`<em className=${s.unsure_hint ? 'lb-bad' : ''} title=${s.unsure_hint || 'T1 自检口径：无法判断一般占 3%~8%'}>${s.unsure_rate}%</em>` : ''}</span>
        <span>错配 <b>${fmt(s.mismatch_n)}</b></span><span>无效 <b>${fmt(s.invalid_n)}</b></span>
        <span>需复核 <b className="lb-warn">${fmt(s.review)}</b></span>
        ${s.unsure_hint ? html`<span className="lb-bad sm">${s.unsure_hint}</span>` : ''}
      </div>`}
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
        ${filtered && html`<a className="sm" onClick=${() => go('label', { ds: 'img', view: 'results' })}>清空筛选</a>`}
      </div>
      <${InfiniteTable} list=${list} columns=${cols} rowKey="id" unit="条" rowSelection=${dsel.rowSelection}
        onRowClick=${(r) => setCur(list.items.indexOf(r))} rowClassName=${(r) => (row && r.id === row.id ? 'td-cur' : '')}
        emptyText=${filtered ? '没有符合条件的数据，换个筛选条件试试' : '还没有 AI 标注数据：切到「标注任务」新建任务'} />
      <${LbItemSheet} row=${row} onClose=${() => setCur(-1)} pos=${row ? { i: cur, n: list.items.length, total: list.total, more: list.hasMore } : null}
        onPrev=${() => go2(cur - 1)} onNext=${() => go2(cur + 1)} />
    <//>`;
  }

  // ------------------------------------------------------------ 原始语料：每个数据集用到的原始资料（MySQL 表），只读阅览
  const cpWidth = { id: 220, img: 84, imgs: 96, time: 104, num: 84 };
  function cpCell(c, s) {
    const en = s.enums.find((e) => e.col === c.col);
    if (en) return (v) => { const o = en.options.find((x) => x.value === String(v ?? '')); return html`<div className="ell sm">${o ? o.label : (v ?? '—')}</div>`; };
    if (c.kind === 'id') return (v) => html`<div className="num sm ell" title=${v}>${v ?? '—'}</div>`;
    if (c.kind === 'long') return (v) => html`<div className="lb-2l sm" title=${v || ''}>${v || '—'}</div>`;
    if (c.kind === 'img') return (v) => (v ? html`<img className="lb-thumb" src=${v} referrerpolicy="no-referrer" loading="lazy" alt="" />` : '—');
    if (c.kind === 'imgs') return (v) => ((v || []).length ? html`<span className="nw"><img className="lb-thumb" style=${{ display: 'inline-block', verticalAlign: 'middle' }} src=${v[0]} referrerpolicy="no-referrer" loading="lazy" alt="" />${v.length > 1 ? html` <span className="muted sm">+${v.length - 1}</span>` : ''}</span>` : html`<span className="muted sm">无图</span>`);
    if (c.kind === 'time') return tdTime;
    if (c.kind === 'num') return (v) => html`<span className="num">${v ?? '—'}</span>`;
    return (v) => html`<div className="ell sm" title=${v || ''}>${v ?? '—'}</div>`;
  }

  function CorpusSheet({ s, row, pos, onClose, onPrev, onNext }) {
    const [d, setD] = useState(null);
    useEffect(() => { setD(null); if (row) api(`/api/lt/corpus/item?${qs({ src: s.key, id: row._id })}`).then(setD).catch((e) => setD({ error: e.message })); }, [s.key, row && row._id]);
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
    const imgs = (d && d.images) || [];
    return html`<${SideSheet} visible=${!!row} onCancel=${onClose} closeOnEsc width=${820}
      title=${row ? html`<span>${s.name} · ${d && d.title ? d.title : ''} <span className="muted sm num" style=${{ fontWeight: 400, marginLeft: 6 }}>${row._id}</span></span>` : ''}
      footer=${row && html`<div className="td-foot">
        <${Button} icon=${html`<${Ic.IconChevronUp} />`} onClick=${onPrev} disabled=${!pos || pos.i <= 0}>上一条<//>
        <${Button} icon=${html`<${Ic.IconChevronDown} />`} onClick=${onNext} disabled=${!pos || (pos.i >= pos.n - 1 && !pos.more)}>下一条<//>
        <span className="muted sm">${pos ? `第 ${fmt(pos.i + 1)} / ${fmt(pos.total)} 条 · ↑↓ 翻页` : ''}</span>
      </div>`}>
      ${!d ? html`<${Spin} />` : d.error ? html`<${Notice} title="读不到这一条" err=${d.error} />` : html`<div className="sm" style=${{ lineHeight: 1.7 }}>
        ${imgs.length ? html`<div className="cp-imgs">${imgs.map((u, i) => html`<a key=${i} href=${u} target="_blank" rel="noreferrer"><img src=${u} referrerpolicy="no-referrer" loading="lazy" alt="" /></a>`)}</div>` : ''}
        ${d.record ? html`<div style=${{ marginBottom: 10 }}><${RecordView} rec=${d.record} /></div>` : ''}
        ${d.text ? html`<div className="gd-txt" style=${{ marginBottom: 10 }}>${d.text}</div>` : ''}
        ${(d.turns || []).length ? html`<div className="chat" style=${{ marginBottom: 10 }}>${d.turns.map((t, i) => html`<div key=${i} className=${'bubble ' + (/游客|用户|usr|user/i.test(t.role) ? 'u' : 'a')}>
          <div className="meta">${t.seq != null ? `#${t.seq} ` : ''}${t.role}${t.refs ? ` · 知识 ${t.refs}` : ''}</div>
          <div className=${'txt' + (/工具|tool/i.test(t.role) || (!t.text && t.tool) ? ' card' : '')}>${t.text || (t.tool ? `调用 ${t.tool}` : '—')}</div>
          ${t.tool_args ? html`<div className="meta num" style=${{ marginTop: 2 }}>参数 ${t.tool_args}</div>` : ''}</div>`)}</div>` : ''}
        ${(d.sources || []).length ? html`<h4>讲解出处 <span className="muted sm">${d.sources.length} 个</span></h4>
          <div style=${{ marginBottom: 8 }}>${d.sources.map((y, i) => html`<div key=${i}><${Tag} size="small" color=${/OTA|社区/.test(y.type) ? 'grey' : 'green'}>${y.type}<//> ${y.url ? html`<a href=${y.url} target="_blank" rel="noreferrer">${y.title || y.publisher || y.url}</a>` : (y.title || y.id)}${y.publisher ? html` <span className="muted">· ${y.publisher}</span>` : ''}</div>`)}</div>` : ''}
        ${d.facts ? html`<h4>事实 <span className="muted sm">${d.facts.length} 条</span> <${Help} text="只有 OTA / 旅游社区出处的，生成时不用" /></h4>
          <table className="kvt"><thead><tr><th>#</th><th>属性</th><th>值</th><th>出处</th></tr></thead><tbody>
          ${d.facts.map((x) => html`<tr key=${x.seq}><td className="num">${x.seq}</td><td className="nw">${x.attr}</td><td>${x.value}</td>
            <td>${x.sources.length ? x.sources.map((y, i) => html`<div key=${i}><${Tag} size="small" color=${/OTA|社区/.test(y.type) ? 'grey' : 'green'}>${y.type}<//> ${y.url ? html`<a href=${y.url} target="_blank" rel="noreferrer">${y.publisher || y.title || y.url}</a>` : (y.publisher || y.title || y.id)}</div>`) : html`<span className="muted">—</span>`}</td></tr>`)}
          </tbody></table>` : ''}
        ${d.passages ? d.passages.map((p, i) => html`<div key=${i} className="lb-text"><span className="muted sm">段落 ${d.passages.length > 1 ? i + 1 : ''}${p.answer ? ` · 答案：${p.answer}` : ''}</span><div>${p.passage || '—'}</div></div>`) : ''}
        ${d.writeback ? html`<h4>AI 结果列 <${Help} text="评论人 ID / 昵称不展示；头像、详情链接已去掉" /> <${Tag} size="small" color=${/需复核/.test(d.flag) ? 'amber' : /成功/.test(d.flag) ? 'green' : 'grey'}>${d.flag}<//></h4>
          <div className="kv sm" style=${{ gridTemplateColumns: '200px minmax(0, 1fr)' }}>${Object.entries(d.writeback).map(([k, v]) => html`<span key=${'k' + k} className="num">${k}</span>
            <div key=${'v' + k} className="num">${v == null ? 'NULL' : typeof v === 'object' ? JSON.stringify(v) : String(v)}</div>`)}</div>` : ''}
        <details open=${!d.text && !(d.turns || []).length && !d.facts && !d.passages && !d.record}><summary className="muted" style=${{ margin: '10px 0 6px' }}>全部字段（${d.fields.length}）</summary>
          <div className="kv sm" style=${{ gridTemplateColumns: '210px minmax(0, 1fr)' }}>${d.fields.map((x) => html`<span key=${'k' + x.col} title=${x.label}><span className="num">${x.col}</span>${x.label ? html`<div className="muted" style=${{ fontSize: 11 }}>${x.label.slice(0, 40)}</div>` : ''}</span>
            <div key=${'v' + x.col} style=${{ whiteSpace: 'pre-wrap' }}>${x.value == null ? html`<span className="muted">NULL</span>` : String(x.value)}</div>`)}</div>
        </details>
      </div>`}
    <//>`;
  }

  function CorpusTable({ ds, s, query }) {
    const keys = ['q', 'scenic', 'city', ...s.enums.map((e) => 'f_' + e.col)];
    const f = Object.fromEntries(keys.map((k) => [k, query[k] || '']));
    const fkey = qs(f);
    const setQ = (patch) => go('corpus', { ds, src: s.key, ...f, ...patch });
    const [kw, setKw] = useState(f.q);
    const [sc, setSc] = useState(f.scenic);
    const [ct, setCt] = useState(f.city);
    const [cur, setCur] = useState(-1);
    useEffect(() => { setKw(f.q); setSc(f.scenic); setCt(f.city); setCur(-1); }, [fkey]); // eslint-disable-line
    const list = useInfinite('/api/lt/corpus/list', { src: s.key, ...f }, 50);
    const row = cur >= 0 ? list.items[cur] : null;
    const go2 = (i) => { if (i < 0) return; if (i < list.items.length) setCur(i); else if (list.hasMore) { list.loadMore(); say.info('正在加载下一页', '稍后再按一次'); } };
    const filtered = keys.some((k) => f[k]);
    const cols = s.columns.map((c) => ({ title: c.title, dataIndex: c.col, width: c.kind === 'long' ? undefined : cpWidth[c.kind] || 130, render: cpCell(c, s) }));
    return html`<${React.Fragment}>
      <div className="td-bar" style=${{ padding: '0 18px 10px' }}>
        <${Input} value=${kw} onChange=${setKw} onEnterPress=${() => setQ({ q: kw.trim() })} onClear=${() => setQ({ q: '' })} showClear
          placeholder="ID 或关键词，回车" prefix=${html`<${Ic.IconSearch} />`} style=${{ width: 220 }} />
        ${s.scenic && html`<${Input} value=${sc} onChange=${setSc} onEnterPress=${() => setQ({ scenic: sc.trim() })} onClear=${() => setQ({ scenic: '' })} showClear
          placeholder="景区 / 景点 ID 或名称，逗号分隔" style=${{ width: 230 }} />`}
        ${s.city && html`<${Input} value=${ct} onChange=${setCt} onEnterPress=${() => setQ({ city: ct.trim() })} onClear=${() => setQ({ city: '' })} showClear
          placeholder="城市，回车" style=${{ width: 120 }} />`}
        ${s.enums.map((e) => html`<${Select} key=${e.col} value=${f['f_' + e.col]} onChange=${(v) => setQ({ ['f_' + e.col]: v ?? '' })} style=${{ width: 150 }}
          optionList=${[{ value: '', label: `全部${e.title}` }, ...e.options.map((o) => ({ value: o.value, label: `${o.label}（${fmt(o.n)}）` }))]} />`)}
        ${filtered && html`<a className="sm" onClick=${() => go('corpus', { ds, src: s.key })}>清空筛选</a>`}
        <span className="grow"></span>
        <span className="muted sm">${list.total != null ? `${filtered ? '符合条件' : '共'} ${list.total >= 100000 ? '10 万+' : fmt(list.total)} 条` : ''}</span>
      </div>
      <${InfiniteTable} list=${list} columns=${cols} rowKey="_id" unit="条" onRowClick=${(r) => setCur(list.items.indexOf(r))}
        rowClassName=${(r) => (row && r._id === row._id ? 'td-cur' : '')} emptyText=${filtered ? '没有符合条件的数据' : '表里还没有数据'} />
      <${CorpusSheet} s=${s} row=${row} onClose=${() => setCur(-1)} pos=${row ? { i: cur, n: list.items.length, total: list.total, more: list.hasMore } : null}
        onPrev=${() => go2(cur - 1)} onNext=${() => go2(cur + 1)} />
    <//>`;
  }

  /** 原始语料：语料切换 + 用途说明 + 列表（没入库的给出入库方法） */
  function CorpusView({ ds, query }) {
    const [srcs, setSrcs] = useState(null);
    useEffect(() => { setSrcs(null); api(`/api/lt/corpus/sources?ds=${ds}`).then((r) => setSrcs(r.sources)).catch((e) => setSrcs({ error: e.message })); }, [ds]);
    const title = `${LT_NAME[ds]} 的原始语料`;
    if (!srcs) return html`<${Card} title=${title} className="fill"><div style=${{ padding: 40, textAlign: 'center' }}><${Spin} /></div><//>`;
    if (srcs.error) return html`<${Card} title=${title} className="fill"><${Notice} title="读不到语料表" err=${srcs.error} style=${{ margin: '0 18px' }} /><//>`;
    const s = srcs.find((x) => x.key === query.src) || srcs[0];
    return html`<${Card} title=${title} className="fill" bodyClass="flush" note=${html`<span><b className="num">${s.table}</b>：${s.use}</span>`}>
      ${srcs.length > 1 && html`<div className="td-bar" style=${{ padding: '0 18px 10px' }}>
        <${RadioGroup} type="button" value=${s.key} onChange=${(e) => go('corpus', { ds, src: e.target.value })}>
          ${srcs.map((x) => html`<${Radio} key=${x.key} value=${x.key}>${x.name}${x.exists ? html` <b className="num">${x.rows >= 10000 ? `~${fmt(Math.round(x.rows / 1000) / 10)} 万` : fmt(x.rows)}</b>` : html` <span className="muted">未入库</span>`}<//>`)}
        <//></div>`}
      ${s.exists ? html`<${CorpusTable} key=${s.key} ds=${ds} s=${s} query=${query} />`
        : html`<div style=${{ padding: '0 18px' }}><${Notice} type="info" title=${html`还没有表 <span className="num">${s.table}</span>`}>
          <${Points} style=${{ marginTop: 6, gap: 6 }} items=${[['db', html`在命令行入库：<code>${s.hint}</code>`], ['link', html`或到 <a onClick=${() => go('dmap')}>数据地图 → 补齐缺的表</a> 一键建表补数据`]]} /><//></div>`}
    <//>`;
  }

  /** 原始语料（独立页）：五个数据集各自用到的原始资料，只读阅览 */
  function CorpusPage({ query }) {
    const ds = LT_DS.some(([k]) => k === query.ds) ? query.ds : 'img';
    return html`<div className="page">
      <${HeadExtra}>
        <${RadioGroup} type="button" value=${ds} onChange=${(e) => go('corpus', { ds: e.target.value })}>
          ${LT_DS.map(([k, n]) => html`<${Radio} key=${k} value=${k}>${n}<//>`)}
        <//>
      <//>
      <${CorpusView} key=${ds} ds=${ds} query=${query} />
    </div>`;
  }

  const LT_HELP = [
    '按《标注规则 T1-T4》让大模型代替标注员，产出带思维链的微调数据',
    'CS / GE / NAR：先生成数据再写思维链，填条数就行，到数就停',
    'IMG：图片已在库里，直接标注',
    'SEN：读客户评论表，看图 + 文字标注，结果写回 AI 结果列（人工复核过的不动）',
    '任务排队依次跑；记录、进度、日志存 MySQL，重启后还在',
    '「标注结果」看思维链、导出交付格式；原始资料在「原始语料」页'];

  function LabelPage({ query, cities }) {
    const ds = LT_DS.some(([k]) => k === query.ds) ? query.ds : 'img';
    const view = query.view === 'results' ? 'results' : 'tasks';
    const tid = Number(query.task || 0);
    const [meta, refreshMeta] = usePoll(() => api('/api/lt/meta'), 0);
    const [creating, setCreating] = useState(false);
    useEffect(() => { setCreating(false); }, [ds]);  // 换数据集：关掉没提交的新建弹窗
    const [clr, setClr] = useState(null);
    const [tick, setTick] = useState(0);
    const info = meta && meta.datasets[ds];
    const ready = !info || info.ready;
    const clearItems = ds === 'img' ? [['review', '清理需复核的标注'], ['legacy', '清理需按 T1 边界重标的'], ['all', '清理全部标注结果']]
      : ds === 'sen' ? [['review', '清理工作台 AI 需复核的（flag 6）'], ['all', '清理工作台的全部 AI 标注（flag 4、6）']]
      : [['review', '清理需复核的（样本或思维链）'], ['all', '清理全部标注结果']];
    return html`<div className="page">
      <${HeadExtra}>
        <${RadioGroup} type="button" value=${ds} onChange=${(e) => go('label', { ds: e.target.value, view: view === 'tasks' ? '' : view })}>
          ${LT_DS.map(([k, n]) => html`<${Radio} key=${k} value=${k}>${n}${meta && meta.busy && meta.busy[k] ? html` <span className="run-dot" title="运行中"></span>` : ''}<//>`)}
        <//>
        ${info && info.flow && html`<${Help} text=${LT_HELP} note=${html`<b>${LT_NAME[ds]}：</b>${info.flow}`} />`}
        <span className="grow"></span>
        <${RadioGroup} type="button" value=${tid ? '' : view} onChange=${(e) => go('label', { ds, view: e.target.value === 'tasks' ? '' : e.target.value })}>
          <${Radio} value="tasks">标注任务<//><${Radio} value="results">标注结果<//>
        <//>
        <${Dropdown} trigger="click" position="bottomRight" disabled=${!ready} render=${html`<${Dropdown.Menu}>
            ${clearItems.map(([k, t]) => html`<${Dropdown.Item} key=${k} type=${k === 'all' ? 'danger' : undefined} onClick=${() => setClr(k)}>${t}<//>`)}
            <${Dropdown.Divider} /><${Dropdown.Item} onClick=${() => setClr('runs')}>清理运行记录<//><//>`}>
          <${Button} type="danger" theme="light" disabled=${!ready} icon=${html`<${Ic.IconDelete} />`}>清理<//>
        <//>
        <${Button} theme="solid" icon=${html`<${Ic.IconPlus} />`} disabled=${!ready} onClick=${() => { refreshMeta(); setCreating(true); }}>新建标注任务<//>
      <//>
      ${meta && !meta.has_key && html`<${Notice} type="warning" title="还没有 AI 的 API Key" style=${{ flex: 'none' }}>标注任务跑不起来：先到 <a onClick=${() => go('settings')}>设置 → AI 判断</a> 填写<//>`}
      ${!ready ? html`<${Card} title=${LT_NAME[ds]} className="fill"><${Notice} type="info" title="这个数据集还没接入" style=${{ margin: '0 18px' }}>${info.reason}<//>
<//>`
        : tid ? html`<${LtTaskDetail} id=${tid} onBack=${() => go('label', { ds })} />`
          : view === 'results' ? (ds === 'img' ? html`<${ImgResults} query=${query} cities=${cities} meta=${meta} tick=${tick} />` : html`<${CotResults} ds=${ds} meta=${meta} query=${query} tick=${tick} />`)
            : html`<${LtTaskList} ds=${ds} tick=${tick} onOpen=${(id) => go('label', { ds, task: id })} />`}
      ${creating && meta && html`<${LtCreate} ds=${ds} meta=${meta} cities=${cities} onClose=${() => setCreating(false)}
        onDone=${(id) => { setCreating(false); setTick((x) => x + 1); refreshMeta(); go('label', id ? { ds, task: id } : { ds }); }} />`}
      ${clr && html`<${LtClear} ds=${ds} scope=${clr} onClose=${() => setClr(null)} onDone=${() => { setClr(null); setTick((x) => x + 1); }} />`}
    </div>`;
  }

  // ------------------------------------------------------------ 顶栏 / 侧栏
  // ------------------------------------------------------------ 数据地图：工作台全部表（按用途分组）、DDL、阅览、迁移；数据源在设置里维护
  const fmtBytes = (n) => (n == null ? '—' : n >= 1073741824 ? (n / 1073741824).toFixed(1) + ' GB' : n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB'
    : n >= 1024 ? Math.round(n / 1024) + ' KB' : n + ' B');
  const fmtTs = (t) => {
    if (!t) return '—';
    const d = new Date(t * 1000); const z = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${z(d.getMonth() + 1)}-${z(d.getDate())} ${z(d.getHours())}:${z(d.getMinutes())}`;
  };
  const dsLabel = (s) => (s ? `${s.name} · ${s.host}:${s.port}/${s.database}` : '—');

  function useDataSources() {
    const [list, setList] = useState(null);
    const load = useCallback(async () => { try { setList((await api('/api/datasources')).items); } catch (e) { say.err(e, '读取数据源失败'); } }, []);
    useEffect(() => { load(); }, []);
    return [list, load];
  }

  /** 新建 / 编辑数据源：密码只进不出，留空 = 不改 */
  function DsEditModal({ value, onClose, onSaved }) {
    const [f, setF] = useState(null);
    const [test, setTest] = useState(null);
    const [busy, setBusy] = useState(false);
    useEffect(() => { setF(value ? { port: 3306, ...value, password: '' } : null); setTest(null); }, [value]);
    if (!f) return null;
    const set = (k) => (v) => setF((o) => ({ ...o, [k]: v }));
    const body = () => ({ ...f, password: f.password || (f.clear ? '__clear__' : '') });
    const runTest = async () => {
      setTest({ loading: true });
      try { setTest(await post('/api/datasources/test', body())); } catch (e) { setTest({ ok: false, error: e.message }); }
    };
    const save = async () => {
      setBusy(true);
      try { const r = await post('/api/datasources', body()); say.ok('数据源已保存'); onSaved && onSaved(r); onClose(); } catch (e) { say.err(e, '保存失败'); }
      setBusy(false);
    };
    return html`<${Modal} title=${ttl(f.id ? `编辑数据源 · ${value.name}` : '新增数据源', '密码只存在工作台设置里，页面上不回显')} visible=${true} onCancel=${onClose} width=${560}
        footer=${html`<${Button} onClick=${runTest} loading=${test && test.loading} icon=${html`<${Ic.IconPulse} />`}>测试连接<//>
          <${Button} theme="solid" onClick=${save} loading=${busy}>保存<//>`}>
      <div className="form" style=${{ gridTemplateColumns: '72px minmax(0, 1fr)' }}>
        <${Field} label="名称"><${Input} value=${f.name} onChange=${set('name')} placeholder="如：生产库、测试库、客户 A" style=${{ flex: 1 }} /><//>
        <${Field} label="主机"><${Input} value=${f.host} onChange=${set('host')} placeholder="IP 或域名" style=${{ flex: 1 }} />
          <${InputNumber} hideButtons value=${f.port} onChange=${set('port')} min=${1} max=${65535} style=${{ width: 100 }} prefix="端口" /><//>
        <${Field} label="用户"><${Input} value=${f.user} onChange=${set('user')} style=${{ flex: 1 }} autoComplete="off" /><//>
        <${Field} label="密码"><${Input} mode="password" value=${f.password} onChange=${set('password')} style=${{ flex: 1 }} autoComplete="new-password"
            placeholder=${f.has_password && !f.clear ? '已保存；留空表示不修改' : '没有密码就留空'} />
          ${f.has_password && html`<${Checkbox} checked=${!!f.clear} onChange=${(e) => set('clear')(e.target.checked)}>清除<//>`}<//>
        <${Field} label="库名" help="迁移目标的库不存在会自动建"><${Input} value=${f.database} onChange=${set('database')} style=${{ flex: 1 }} /><//>
        <${Field} label="备注"><${Input} value=${f.note} onChange=${set('note')} placeholder="可选" style=${{ flex: 1 }} /><//>
      </div>
      ${test && !test.loading && (test.ok
        ? html`<${Notice} type=${test.db_exists ? 'success' : 'warning'} title=${`连通了 · ${test.ms} ms`} style=${{ marginTop: 14 }}>
            ${test.version} · ${test.db_exists ? html`库 <b>${f.database}</b> 里有工作台的表 ${test.tables} / ${test.total} 张` : html`库 <b>${f.database}</b> 还不存在，当迁移目标时会自动建`}<//>`
        : html`<${Notice} title="没连通" err=${test.error} style=${{ marginTop: 14 }} />`)}
    <//>`;
  }

  /** 设置 → 数据源 */
  function DataSourcesCard() {
    const [list, load] = useDataSources();
    const [edit, setEdit] = useState(null);
    const [tests, setTests] = useState({});
    const test = async (s) => {
      setTests((o) => ({ ...o, [s.id]: { loading: true } }));
      let r; try { r = await post('/api/datasources/test', { id: s.id }); } catch (e) { r = { ok: false, error: e.message }; }
      setTests((o) => ({ ...o, [s.id]: r }));
    };
    const remove = (s) => confirmBox({
      title: `删除数据源「${s.name}」`, danger: true, okText: '删除',
      points: [['del', '只删工作台里保存的连接信息（地址、账号、密码）'], ['keep', '数据库和里面的数据都不动，之后可以再加回来']],
      onOk: async () => { try { await post('/api/datasources/delete', { id: s.id }); say.ok('数据源已删除'); load(); } catch (e) { say.err(e, '删除失败'); } },
    });
    return html`<${Card} title="数据源" sub=${list ? `${list.length} 个` : ''} style=${{ flex: 'none' }}
        note="数据地图切换着看、迁移时选源和目标"
        help=${['第一个是工作台当前连的库（来自 config.yaml，只读）', '其余在这里加', '密码只存不回显']}
        extra=${html`<${Button} size="small" icon=${html`<${Ic.IconPlus} />`} onClick=${() => setEdit({})}>新增<//>
          <${Button} size="small" theme="borderless" onClick=${() => go('dmap')}>去数据地图<//>`}>
      ${!list ? html`<${Spin} />` : html`<div className="ds-list">${list.map((s) => {
        const t = tests[s.id];
        return html`<div className="ds-row" key=${s.id}>
          <div className="cell-2" style=${{ flex: 1, minWidth: 0 }}>
            <div className="t ell">${s.name}${s.builtin && html` <${Tag} size="small" color="violet">当前库<//>`}${!s.has_password && html` <${Tag} size="small">无密码<//>`}</div>
            <div className="d ell num">${s.user}@${s.host}:${s.port}/${s.database}${s.note ? ` · ${s.note}` : ''}</div>
            ${t && !t.loading && html`<div className="sm" style=${{ color: t.ok ? '#15803d' : '#c62828' }}>${t.ok
              ? `连通 · ${t.version} · ${t.db_exists ? `工作台的表 ${t.tables} / ${t.total}` : '库不存在'} · ${t.ms} ms` : t.error}</div>`}
          </div>
          <${Button} size="small" onClick=${() => test(s)} loading=${t && t.loading}>测试<//>
          ${!s.builtin && html`<${Button} size="small" onClick=${() => setEdit(s)}>编辑<//>
            <${Button} size="small" type="danger" theme="borderless" onClick=${() => remove(s)}>删除<//>`}
        </div>`;
      })}</div>`}
      <${DsEditModal} value=${edit} onClose=${() => setEdit(null)} onSaved=${load} />
    <//>`;
  }

  /** 表详情里的字段表：固定在抽屉剩下的高度里，表头固定、只有表体滚动；列宽固定，长内容省略号 + 鼠标停留看全文 */
  function DmCols({ d }) {
    const box = useRef(null); const h = useHeight(box);
    const cols = [
      { title: '字段', dataIndex: 'name', width: 260, render: (v, r) => html`<div className="dm-fn"><span className="num ell" title=${v}>${v}</span>
          ${d.pk.includes(v) && html`<${Tag} size="small" color="violet">主键<//>`}${r.generated && html`<${Tag} size="small" color="cyan">生成列<//>`}
          ${r.masked && html`<${Tag} size="small" color="amber" title="阅览时打码">${r.masked}<//>`}</div>` },
      { title: '类型', dataIndex: 'type', width: 170, render: (v, r) => html`<div className="cell-2"><div className="num sm ell" title=${v}>${v}</div>${!r.nullable && html`<div className="d">NOT NULL</div>`}</div>` },
      { title: '默认', dataIndex: 'default', width: 150, render: (v, r) => html`<div className="sm muted ell" title=${(v ?? '') + ' ' + r.extra}>${v ?? (r.nullable ? 'NULL' : '—')}${r.extra && !r.generated ? ` · ${r.extra}` : ''}</div>` },
      { title: '说明', dataIndex: 'comment', render: (v) => html`<div className="sm dm-cm-t">${v || html`<span className="muted">—</span>`}</div>` },
    ];
    return html`<div className="dm-cols" ref=${box}>${h > 0 && html`<${Table} size="middle" tableLayout="fixed" columns=${cols} dataSource=${d.columns}
      rowKey="name" pagination=${false} scroll=${{ y: Math.max(120, h - 45) }} />`}</div>`;
  }

  /** 表详情：概况与字段 / DDL / 数据 */
  function DmSheet({ ds, name, onClose }) {
    const [d, setD] = useState(null);
    const [err, setErr] = useState(null);
    const [tab, setTab] = useState('cols');
    const [cnt, setCnt] = useState(null);
    useEffect(() => {
      if (!name) return;
      setD(null); setErr(null); setCnt(null);
      api(`/api/dm/table?${qs({ ds, name })}`).then(setD).catch((e) => setErr(e.message));
    }, [ds, name]);
    const count = async () => { setCnt({ loading: true }); try { setCnt(await api(`/api/dm/count?${qs({ ds, name })}`)); } catch (e) { setCnt({ error: e.message }); } };
    const copy = async () => { try { await navigator.clipboard.writeText(d.ddl); say.ok('建表语句已复制'); } catch (e) { say.warn('没能复制', '浏览器不允许网页写剪贴板，手动选中复制'); } };
    return html`<${SideSheet} visible=${!!name} onCancel=${onClose} closeOnEsc width=${1080} bodyStyle=${{ display: 'flex', flexDirection: 'column', minHeight: 0 }}
        title=${html`<span className="num">${name}</span>${d && d.desc && html` <${Help} text=${`${d.group} · ${d.desc}`} />`}`}>
      ${err ? html`<${Notice} title="读不到这张表" err=${err} />` : !d ? html`<${Spin} />` : !d.exists
        ? html`<${Empty} description=${`这个数据源上还没有 ${name}`} />`
        : html`<${Tabs} activeKey=${tab} onChange=${setTab} type="button" className="dm-tabs">
          <${TabPane} tab="概况与字段" itemKey="cols">
            <div className="dm-pane"><div className="kv dm-kv">
              <span>库</span><div className="num">${d.schema}</div>
              <span>表注释</span><div>${d.comment || '—'}</div>
              <span>行数</span><div>约 ${fmt(d.rows)} 行（估算）
                ${cnt && cnt.count != null ? html` · 精确 <b className="num">${fmt(cnt.count)}</b> 行（${cnt.ms} ms）` : cnt && cnt.error ? html` · <span style=${{ color: '#c62828' }}>${cnt.error}</span>`
                  : html` <${Button} size="small" theme="borderless" loading=${cnt && cnt.loading} onClick=${count}>精确计数<//>`}</div>
              <span>大小</span><div>数据 ${fmtBytes(d.data_bytes)} · 索引 ${fmtBytes(d.index_bytes)}</div>
              <span>引擎 / 排序</span><div className="num">${d.engine || '—'} · ${d.collation || '—'}</div>
              <span>建表 / 更新</span><div className="num">${fmtTs(d.created)} · ${fmtTs(d.updated)}</div>
              <span>索引</span><div>${d.indexes.map((i) => html`<span key=${i.name} className="dm-idx num"><b>${i.name}</b>${i.unique && i.name !== 'PRIMARY' ? ' 唯一' : ''}（${i.columns.join(', ')}）</span>`)}</div>
            </div>
            <${DmCols} d=${d} /></div>
          <//>
          <${TabPane} tab="DDL" itemKey="ddl">
            <div style=${{ textAlign: 'right', marginBottom: 8 }}><${Button} size="small" icon=${html`<${Ic.IconCopy} />`} onClick=${copy}>复制<//></div>
            <pre className="log dm-ddl">${d.ddl}</pre>
          <//>
          <${TabPane} tab="数据" itemKey="data">${tab === 'data' && html`<${DmPreview} ds=${ds} t=${d} />`}<//>
        <//>`}
    <//>`;
  }

  function DmPreview({ ds, t }) {
    const [page, setPage] = useState(0);
    const [p, setP] = useState(null);
    const [err, setErr] = useState(null);
    const [row, setRow] = useState(null);
    const size = 50;
    useEffect(() => {
      if (t.blocked) return;
      setErr(null);
      api(`/api/dm/preview?${qs({ ds, name: t.name, offset: page * size, limit: size })}`).then(setP).catch((e) => setErr(e.message));
    }, [ds, t.name, page]);
    if (t.blocked) return html`<${Notice} type="warning" title="这张表不能阅览">里面存着 AI Key 和数据源密码；字段和建表语句照常可看<//>`;
    if (err) return html`<${Notice} title="读不到数据" err=${err} />`;
    if (!p) return html`<${Spin} />`;
    const show = (v) => (v == null ? html`<span className="muted">NULL</span>` : typeof v === 'string' ? v.slice(0, 120) : String(v));
    const masked = p.columns.filter((c) => c.masked).map((c) => c.name);
    return html`<div>
      <div className="dm-pager">
        <span className="muted sm">${p.order}；第 ${fmt(p.offset + 1)}–${fmt(p.offset + p.rows.length)} 行${masked.length ? `；${masked.join('、')} 打码` : ''}</span>
        <span className="grow"></span>
        <${Button} size="small" disabled=${page === 0} onClick=${() => setPage(page - 1)}>上一页<//>
        <${Button} size="small" disabled=${!p.more} onClick=${() => setPage(page + 1)}>下一页<//>
      </div>
      <div className="dm-grid">
        <table><thead><tr>${p.columns.map((c) => html`<th key=${c.name} className=${c.masked ? 'masked' : ''}>${c.name}${c.pk ? ' 🔑' : ''}</th>`)}</tr></thead>
          <tbody>${p.rows.map((r, i) => html`<tr key=${i} onClick=${() => setRow(r)}>${p.columns.map((c) => html`<td key=${c.name}>${show(r[c.name])}</td>`)}</tr>`)}</tbody></table>
        ${!p.rows.length && html`<${Empty} description="没有数据" />`}
      </div>
      <${Modal} title="整行内容" visible=${!!row} onCancel=${() => setRow(null)} footer=${null} width=${820}>
        ${row && html`<table className="kvt">${Object.entries(row).map(([k, v]) => html`<tr key=${k}><th className="num">${k}</th>
          <td style=${{ whiteSpace: 'pre-wrap', wordBreak: 'break-all' }}>${v == null ? html`<span className="muted">NULL</span>` : String(v)}</td></tr>`)}</table>`}
      <//>
    </div>`;
  }

  const IF_EXISTS_OPT = [['keep', '保留，补没有的数据（可重跑）'], ['skip', '跳过这张表'], ['truncate', '清空后重推'], ['drop', '删表重建']];
  const MODE_OPT = [['ignore', '主键冲突跳过'], ['replace', '覆盖'], ['insert', '冲突报错']];

  /** 迁移：选源 / 目标数据源、选项，提交后在右侧看进度 */
  function MigrateModal({ visible, sources, from, tables, missing, settingsTable, onClose, onStarted }) {
    const [o, setO] = useState({});
    const [busy, setBusy] = useState(false);
    useEffect(() => {
      if (visible) setO({ from, to: ((sources || []).find((s) => s.id !== from) || {}).id, if_exists: 'keep', mode: 'ignore', workers: 2, schema_only: false, resume: false, comments: true, confirm: '', confirm_settings: false });
    }, [visible]);
    if (!visible) return null;
    const set = (k) => (v) => setO((x) => ({ ...x, [k]: v && v.target ? v.target.value : v }));
    const chk = (k) => (e) => setO((x) => ({ ...x, [k]: !!e.target.checked }));
    const to = (sources || []).find((s) => s.id === o.to);
    const danger = o.if_exists === 'drop' || o.if_exists === 'truncate';
    const hasSettings = tables.includes(settingsTable);
    const start = async () => {
      setBusy(true);
      try { const j = await post('/api/dm/migrate', { ...o, tables }); say.ok('迁移已开始', '右侧任务列表看进度'); onStarted(j); onClose(); } catch (e) { say.err(e, '迁移没开始'); }
      setBusy(false);
    };
    const opts = (sources || []).map((s) => ({ value: s.id, label: dsLabel(s) }));
    return html`<${Modal} title=${ttl(`迁移 ${tables.length} 张表`, ['目标库不存在会自动建；表按源库的建表语句建，字符集自动适配目标版本', '推完逐表核对行数；生成列不推，目标自己算', '和命令行 python run.py migrate 是同一套逻辑'])} visible=${true} onCancel=${onClose} width=${680}
        footer=${html`<${Button} onClick=${onClose}>取消<//><${Button} theme="solid" type=${danger ? 'danger' : 'primary'} loading=${busy} onClick=${start}
          disabled=${!o.to || o.to === o.from || (danger && o.confirm !== (to && to.database)) || (hasSettings && !o.confirm_settings)}>开始迁移<//>`}>
      <div className="form" style=${{ gridTemplateColumns: '96px minmax(0, 1fr)' }}>
        <${Field} label="源"><${Select} value=${o.from} onChange=${set('from')} optionList=${opts} style=${{ flex: 1 }} /><//>
        <${Field} label="目标"><${Select} value=${o.to} onChange=${set('to')} optionList=${opts.filter((x) => x.value !== o.from)} style=${{ flex: 1 }}
          placeholder="先在 设置 → 数据源 里加" emptyContent="没有别的数据源：先在 设置 → 数据源 里加" /><//>
        <${Field} label="表"><div className="dm-tags">${tables.map((n) => html`<${Tag} key=${n} size="small" color=${(missing || []).includes(n) ? 'amber' : undefined}>${n}<//>`)}</div><//>
        ${(missing || []).length > 0 && html`<${Field} label="源库没有" help=${[`在目标库按项目建表语句建表${o.schema_only ? '' : '，再从 data/ 补数据（补不了的留空表）'}`, 'data/ 里有参考资料、客户景区 CSV、携程主档、前身项目交付数据']}>
          <span className="sm">黄色的 <b>${missing.length}</b> 张</span><//>`}
        <${Field} label="目标已有同名表"><${RadioGroup} type="button" value=${o.if_exists} onChange=${set('if_exists')}>
          ${IF_EXISTS_OPT.map(([k, t]) => html`<${Radio} key=${k} value=${k}>${t}<//>`)}<//><//>
        <${Field} label="写入"><${RadioGroup} type="button" value=${o.mode} onChange=${set('mode')}>${MODE_OPT.map(([k, t]) => html`<${Radio} key=${k} value=${k}>${t}<//>`)}<//><//>
        <${Field} label="其他"><${Checkbox} checked=${o.schema_only} onChange=${chk('schema_only')}>只建表不推数<//>
          <${Checkbox} checked=${o.resume} onChange=${chk('resume')}>断点续推 <${Help} text="从目标表已有的最大主键往后推，上次停了接着来" /><//>
          <${Checkbox} checked=${o.comments} onChange=${chk('comments')}>同步注释 <${Help} text="迁完把目标表的表 / 字段注释改成项目统一的说明" /><//>
          <span className="lbl">并行</span><${InputNumber} hideButtons value=${o.workers} onChange=${set('workers')} min=${1} max=${8} style=${{ width: 80 }} suffix="张" /><//>
        ${danger && html`<${Field} label="确认"><div style=${{ flex: 1 }}>
          <${Notice} type="danger" title="会删掉目标库同名表的数据" style=${{ marginBottom: 8 }}>输入目标库名 <b className="num">${to ? to.database : ''}</b> 确认<//>
          <${Input} value=${o.confirm} onChange=${set('confirm')} placeholder=${to ? to.database : ''} /></div><//>`}
        ${hasSettings && html`<${Field} label="设置表"><div className=${'del-src' + (o.confirm_settings ? ' on' : '')} style=${{ marginTop: 0, flex: 1 }} onClick=${() => setO((x) => ({ ...x, confirm_settings: !x.confirm_settings }))}>
          <${Checkbox} checked=${o.confirm_settings} />
          <div><b>确认要迁 <span className="num">${settingsTable}</span></b><div className="d">里面存着 AI Key 和数据源密码，迁过去目标库的人能看到</div></div></div><//>`}
      </div>
    <//>`;
  }

  /** 右侧：迁移任务列表 + 进度和日志 */
  function MigrationsCard({ focus, onDone, empty = '勾选左边的表点「迁移选中」，或点「补齐缺的表」' }) {
    const [list, refresh] = usePoll(() => api('/api/dm/migrations'), 3000);
    const [cur, setCur] = useState(null);
    const [job, setJob] = useState(null);
    useEffect(() => { if (focus) { setCur(focus.id); refresh(); } }, [focus]);
    useEffect(() => {
      if (!cur) { setJob(null); return undefined; }
      let alive = true; let since = 0; let lines = [];
      const tick = async () => {
        try {
          const j = await api(`/api/dm/migrations/${cur}?since=${since}`);
          if (!alive) return;
          lines = lines.concat(j.log); since = j.log_total;
          setJob({ ...j, log: lines });
          if (j.status !== 'running') { clearInterval(t); refresh(); onDone && onDone(j); }
        } catch (e) { if (alive) setJob({ error: e.message }); clearInterval(t); }
      };
      const t = setInterval(tick, 1000); tick();
      return () => { alive = false; clearInterval(t); };
    }, [cur]);
    const ST = { running: ['blue', '进行中'], done: ['green', '完成'], failed: ['red', '有失败'], stopped: ['grey', '已停止'] };
    const stop = async () => { try { await post(`/api/dm/migrations/${cur}/stop`); say.info('正在停止', '正在推的表写完当前这段就停，已写入的保留'); } catch (e) { say.err(e, '停止失败'); } };
    const items = (list && list.items) || [];
    return html`<${Card} title="迁移 / 补表任务" sub=${items.length ? `${items.length} 个` : ''} className="fill" bodyClass="scroll"
        note="本次启动以来的迁移和补表任务"
        help=${['服务重启后列表清空，写进去的数据不受影响', '停止：当前这段写完就停，已写的保留；之后选「断点续推」接着来', '补表只往空表里写，重跑会接着补没写的']}>
      ${!items.length && html`<${Empty} description=${empty} />`}
      ${items.map((j) => html`<div key=${j.id} className=${'job-item' + (cur === j.id ? ' on' : '')} onClick=${() => setCur(cur === j.id ? null : j.id)}>
        <div style=${{ display: 'flex', gap: 8, alignItems: 'center' }}><${Tag} size="small" color=${ST[j.status][0]}>${j.stopping ? '停止中' : ST[j.status][1]}<//>
          <span className="sm ell" style=${{ flex: 1 }}>${j.kind === 'ensure' ? html`<b>补表</b> · ${j.to.name}${j.from ? `（从 ${j.from.name} 复制）` : ''}` : `${j.from.name} → ${j.to.name}`}</span><span className="num sm muted">${j.done}/${j.total}</span></div>
        <div className="muted sm num" style=${{ marginTop: 2 }}>${fmtTs(j.started)} · ${j.total} 张表</div>
        ${j.status === 'running' && html`<${Progress} percent=${pct(j.done, j.total)} size="small" style=${{ marginTop: 4 }} />`}
      </div>`)}
      ${job && !job.error && html`<div className="dm-job">
        <div style=${{ display: 'flex', alignItems: 'center', gap: 8, margin: '10px 0 6px' }}>
          <b className="sm">日志</b><span className="grow" style=${{ flex: 1 }}></span>
          ${job.status === 'running' && html`<${Button} size="small" type="danger" onClick=${stop} disabled=${job.stopping}>${job.stopping ? '停止中…' : '停止'}<//>`}
        </div>
        <${LogBox} lines=${job.log.map((l) => l.msg)} live=${job.status === 'running'} title=${`迁移 / 补表 #${job.id}`} style=${{ height: 360 }} />
      </div>`}
    <//>`;
  }

  /** 补齐缺的表：按项目建表语句建表，空表从 data/（或另一个数据源）补数据 */
  function EnsureModal({ visible, sources, ds, items, settingsTable, onClose, onStarted }) {
    const miss = (items || []).filter((i) => !i.exists && !i.schema);
    const [o, setO] = useState({});
    const [busy, setBusy] = useState(false);
    useEffect(() => { if (visible) setO({ tables: miss.map((i) => i.name), fill: true, copy_from: '', confirm_settings: false }); }, [visible]);
    if (!visible) return null;
    const cur = (sources || []).find((s) => s.id === ds);
    const pick = (n, on) => setO((x) => ({ ...x, tables: on ? [...new Set([...x.tables, n])] : x.tables.filter((y) => y !== n) }));
    const needConfirm = o.fill && o.copy_from && (o.tables || []).includes(settingsTable);
    const start = async () => {
      setBusy(true);
      try { const j = await post('/api/dm/ensure', { ds, ...o }); say.ok('补表已开始', '右侧任务列表看进度'); onStarted(j); onClose(); } catch (e) { say.err(e, '补表没开始'); }
      setBusy(false);
    };
    return html`<${Modal} title=${ttl(`补齐缺的表 · ${cur ? cur.name : ds}`, ['按项目建表语句建，表 / 字段注释齐全', '只往空表里写，已有数据的表不动', '和命令行 python run.py ensure-tables 是同一套逻辑'])} visible=${true} onCancel=${onClose} width=${760}
        footer=${html`<${Button} onClick=${onClose}>取消<//><${Button} theme="solid" loading=${busy} onClick=${start} disabled=${!(o.tables || []).length || (needConfirm && !o.confirm_settings)}>
          开始补表（${(o.tables || []).length} 张）<//>`}>
      ${!miss.length ? html`<${Empty} description="工作台的表这里都有" />` : html`<div>
        <div className="form" style=${{ gridTemplateColumns: '96px minmax(0, 1fr)', marginBottom: 10 }}>
          <${Field} label="数据"><${Checkbox} checked=${o.fill} onChange=${(e) => setO((x) => ({ ...x, fill: !!e.target.checked }))}>建好后往空表里写数据<//>
            ${o.fill && html`<span className="lbl">数据从</span><${Select} value=${o.copy_from} onChange=${(v) => setO((x) => ({ ...x, copy_from: v || '' }))} style=${{ width: 300 }}
              optionList=${[{ value: '', label: 'data/ 目录（项目自带的数据文件）' }, ...(sources || []).filter((s) => s.id !== ds).map((s) => ({ value: s.id, label: `复制自 ${dsLabel(s)}` }))]} />`}<//>
          ${needConfirm && html`<${Field} label="设置表"><div className=${'del-src' + (o.confirm_settings ? ' on' : '')} style=${{ marginTop: 0, flex: 1 }} onClick=${() => setO((x) => ({ ...x, confirm_settings: !x.confirm_settings }))}>
            <${Checkbox} checked=${o.confirm_settings} />
            <div><b>确认要复制 <span className="num">${settingsTable}</span></b><div className="d">里面存着 AI Key 和数据源密码，复制过来这个库的人都能看到</div></div></div><//>`}
        </div>
        <div style=${{ maxHeight: 440, overflow: 'auto' }}><table className="dm-t sm"><thead><tr><th style=${{ width: 34 }}><${Checkbox} checked=${(o.tables || []).length === miss.length}
            onChange=${(e) => setO((x) => ({ ...x, tables: e.target.checked ? miss.map((i) => i.name) : [] }))} /></th><th>缺的表</th><th>${o.fill ? (o.copy_from ? '数据' : '数据从哪来') : ''}</th></tr></thead>
          <tbody>${miss.map((i) => html`<tr key=${i.name}><td><${Checkbox} checked=${(o.tables || []).includes(i.name)} onChange=${(e) => pick(i.name, e.target.checked)} /></td>
            <td><div className="cell-2"><div className="t num">${i.name}</div><div className="d">${i.group} · ${(i.desc || '').replace(/（.*$/, '')} <${Help} text=${i.desc} /></div></div></td>
            <td className="sm">${!o.fill ? html`<span className="muted">只建表</span>` : o.copy_from ? html`<span className="muted">源库有就复制，没有就从 data/ 补</span>`
              : i.fill ? html`${i.fill.how}${/建空表/.test(i.fill.how) ? '' : i.fill.files ? html` <${Tag} size="small" color="green">文件在<//>` : html` <${Tag} size="small" color="amber">文件不在，建空表<//>`}` : '—'}</td></tr>`)}
          </tbody></table></div>
</div>`}
    <//>`;
  }

  /** 同步注释：库里表 / 字段注释和项目不一致的，改成项目的（只改注释） */
  function CommentsModal({ visible, ds, onClose, onApplied }) {
    const [d, setD] = useState(null);
    const [busy, setBusy] = useState(false);
    const [res, setRes] = useState(null);
    useEffect(() => { if (!visible) return; setD(null); setRes(null); api(`/api/dm/comments?${qs({ ds })}`).then(setD).catch((e) => setD({ error: e.message })); }, [visible, ds]);
    if (!visible) return null;
    const items = (d && d.items) || [];
    const gen = items.reduce((n, t) => n + t.columns.filter((c) => c.generated).length, 0);
    const apply = async () => {
      setBusy(true);
      try { const r = await post('/api/dm/comments/apply', { ds, tables: items.map((t) => t.name) }); setRes(r); say.ok('注释已同步'); onApplied && onApplied(); } catch (e) { say.err(e, '同步注释失败'); }
      setBusy(false);
    };
    return html`<${Modal} title=${ttl('同步表 / 字段注释', ['库里工作台的表，注释和项目不一致的改成项目的', '只改注释，类型、默认值、可空都不变', '生成列的注释不改（改会重建表）', '展开每张表看每个字段改成什么'])} visible=${true} onCancel=${onClose} width=${860}
        footer=${html`<${Button} onClick=${onClose}>${res ? '关闭' : '取消'}<//>${!res && html`<${Button} theme="solid" loading=${busy} disabled=${!items.length} onClick=${apply}>同步 ${items.length} 张表<//>`}`}>
      ${!d ? html`<${Spin} />` : d.error ? html`<${Notice} title="对比注释失败" err=${d.error} />`
        : res ? html`<pre className="log" style=${{ maxHeight: 420 }}>${(res.log || []).join('\n') || '没有要改的'}</pre>`
        : !items.length ? html`<${Empty} description="这个库里工作台的表，注释都和项目一致" />` : html`<div>
        <div className="sm" style=${{ marginBottom: 10 }}><b>${items.length}</b> 张表的注释和项目不一致${gen ? html`<span className="muted">（${gen} 个生成列不改）</span>` : ''}</div>
        <div style=${{ maxHeight: 460, overflow: 'auto' }}>${items.map((t) => html`<details key=${t.name} className="dm-cm">
          <summary><b className="num">${t.name}</b> <span className="muted sm">${t.table ? '表注释、' : ''}${t.columns.length} 个字段</span></summary>
          <table className="dm-t sm"><thead><tr><th style=${{ width: 180 }}>字段</th><th>库里现在</th><th>改成</th></tr></thead><tbody>
            ${t.table && html`<tr><td><i>（表注释）</i></td><td className="muted">${t.table.old || '（空）'}</td><td>${t.table.new}</td></tr>`}
            ${t.columns.map((c) => html`<tr key=${c.name}><td className="num">${c.name}${c.generated ? html` <${Tag} size="small" color="amber">生成列，不改<//>` : ''}</td>
              <td className="muted">${c.old || '（空）'}</td><td>${c.new}</td></tr>`)}
          </tbody></table></details>`)}</div></div>`}
    <//>`;
  }

  function DataMapPage({ query }) {
    const [sources, reloadSources] = useDataSources();
    const ds = query.ds || 'default';
    const [d, setD] = useState(null);
    const [err, setErr] = useState(null);
    const [sel, setSel] = useState([]);
    const [kw, setKw] = useState('');
    const [migrate, setMigrate] = useState(false);
    const [ensure, setEnsure] = useState(false);
    const [comments, setComments] = useState(false);
    const [focus, setFocus] = useState(null);
    const [edit, setEdit] = useState(null);
    const load = useCallback(async () => {
      setErr(null);
      try { setD(await api(`/api/dm/tables?${qs({ ds })}`)); } catch (e) { setD(null); setErr(e.message); }
    }, [ds]);
    useEffect(() => { setD(null); setSel([]); load(); }, [ds]);
    const open = (name) => go('dmap', { ...query, t: name });
    const items = (d && d.items) || [];
    const k = kw.trim().toLowerCase();
    const shown = items.filter((i) => !k || i.name.toLowerCase().includes(k) || (i.desc || '').toLowerCase().includes(k) || (i.comment || '').toLowerCase().includes(k));
    const toggle = (names, on) => setSel((s) => (on ? [...new Set([...s, ...names])] : s.filter((x) => !names.includes(x))));
    const cur = (sources || []).find((s) => s.id === ds);
    const settingsTable = (items.find((i) => i.key === 'settings') || {}).name;
    const canSel = (i) => i.exists || !i.schema; // 缺的表也能选：迁移时在目标库按项目建表语句建、从 data/ 补数据
    const sm = d && d.summary;
    return html`<div className="page">
      <${HeadExtra}>
        <${Select} value=${ds} onChange=${(v) => go('dmap', { ds: v })} style=${{ width: 300 }}
          optionList=${(sources || []).map((s) => ({ value: s.id, label: dsLabel(s) }))} />
        <${Button} icon=${html`<${Ic.IconPlus} />`} onClick=${() => setEdit({})} title="新增数据源" aria-label="新增数据源" />
        ${sm && html`<span className="chip2">工作台的表 <b>${sm.total}</b> 张 · 这里有 <b>${sm.exists}</b>${sm.missing ? html` · 缺 <b>${sm.missing}</b>` : ''}</span>
          <span className="chip2 dm-sum2">约 <b>${fmt(sm.rows)}</b> 行 · <b>${fmtBytes(sm.bytes)}</b></span>`}
        <span className="grow" style=${{ flex: 1 }}></span>
        ${sm && sm.missing > 0 && html`<${Button} icon=${html`<${Ic.IconPlusCircle} />`} onClick=${() => setEnsure(true)}>补齐缺的表（${sm.missing}）<//>`}
        <${Button} icon=${html`<${Ic.IconEdit} />`} disabled=${!d} onClick=${() => setComments(true)}>同步注释<//>
        <${Button} theme="solid" icon=${html`<${Ic.IconExport} />`} disabled=${!sel.length} onClick=${() => setMigrate(true)}>迁移选中${sel.length ? `（${sel.length}）` : ''}<//>
      <//>
      <div className="row2 fill" style=${{ gridTemplateColumns: 'minmax(0, 1fr) 380px' }}>
        <${Card} className="fill" bodyClass="scroll flush" title="表清单" sub=${cur ? `${cur.name} · ${cur.database}${d ? ' · ' + d.version : ''}` : ''}
          extra=${html`<${Input} size="small" value=${kw} onChange=${setKw} showClear placeholder="搜表名 / 说明" style=${{ width: 200 }} prefix=${html`<${Ic.IconSearch} style=${{ marginLeft: 6 }} />`} />
            <${Button} size="small" icon=${html`<${Ic.IconRefresh} />`} onClick=${load} title="刷新" />`}
          note="工作台用到的全部 MySQL 表，按用途分组"
          help=${['行数、大小是估算值，点开表可精确计数', '点一行看字段、建表语句、数据', '勾选后可迁移到别的数据源（这里没有的表也能勾）', '「补齐缺的表」：在当前库建缺的表并写数据', '「同步注释」：把表 / 字段注释改成项目统一的说明']}>
          ${err ? html`<${Notice} title="连不上这个数据源" err=${err} style=${{ margin: 16 }} />` : !d ? html`<div style=${{ padding: 24 }}><${Spin} /></div>`
            : html`<table className="dm-t">
              <thead><tr><th style=${{ width: 34 }}><${Checkbox} checked=${shown.filter(canSel).length > 0 && shown.filter(canSel).every((i) => sel.includes(i.name))}
                  onChange=${(e) => toggle(shown.filter(canSel).map((i) => i.name), e.target.checked)} /></th>
                <th>表</th><th style=${{ width: 70 }}>状态</th><th style=${{ width: 110, textAlign: 'right' }}>行数（估）</th><th style=${{ width: 90, textAlign: 'right' }}>大小</th><th style=${{ width: 130 }}>更新</th></tr></thead>
              ${d.groups.map((g) => {
                const rows = shown.filter((i) => i.group === g.name);
                if (!rows.length) return null;
                const ex = rows.filter(canSel).map((i) => i.name);
                return html`<tbody key=${g.name}>
                  <tr className="grp"><td><${Checkbox} disabled=${!ex.length} checked=${ex.length > 0 && ex.every((n) => sel.includes(n))} onChange=${(e) => toggle(ex, e.target.checked)} /></td>
                    <td colSpan=${5}><b>${g.name}</b><span className="muted sm">　${rows.length} 张</span> <${Help} text=${g.desc} /></td></tr>
                  ${rows.map((i) => html`<tr key=${i.name} className=${(i.exists ? '' : 'miss') + (query.t === i.name ? ' on' : '')} onClick=${() => open(i.name)}>
                    <td onClick=${(e) => e.stopPropagation()}><${Checkbox} disabled=${!canSel(i)} checked=${sel.includes(i.name)} onChange=${(e) => toggle([i.name], e.target.checked)} /></td>
                    <td><div className="cell-2"><div className="t num">${i.name}${i.blocked && html` <${Tag} size="small" color="amber">不给阅览<//>`}${i.private && html` <${Tag} size="small" color="amber">评论人打码<//>`}</div>
                      <div className="d ell">${(i.desc || '').replace(/（.*$/, '')}${i.desc && html`<span onClick=${(e) => e.stopPropagation()}><${Help} text=${[i.desc, i.comment && i.comment !== i.desc ? i.comment : ''].filter(Boolean)} /></span>`}</div></div></td>
                    <td>${i.exists ? stTag('green', '有') : html`<span title=${i.fill ? `补的时候：${i.fill.how}${i.fill.files || /建空表/.test(i.fill.how) ? '' : '（文件不在，建空表）'}` : ''}>${stTag('grey', '没有')}</span>`}</td>
                    <td className="num" style=${{ textAlign: 'right' }}>${i.exists ? fmt(i.rows) : '—'}</td>
                    <td className="num" style=${{ textAlign: 'right' }}>${i.exists ? fmtBytes((i.data_bytes || 0) + (i.index_bytes || 0)) : '—'}</td>
                    <td className="num sm muted nw">${i.exists ? fmtTs(i.updated || i.created) : ''}</td>
                  </tr>`)}
                </tbody>`;
              })}
            </table>`}
        <//>
        <${MigrationsCard} focus=${focus} onDone=${(j) => { if (j.to.id === ds || (j.from && j.from.id === ds)) load(); }} />
      </div>
      <${DmSheet} ds=${ds} name=${query.t} onClose=${() => go('dmap', { ...query, t: '' })} />
      <${MigrateModal} visible=${migrate} sources=${sources} from=${ds} tables=${sel} settingsTable=${settingsTable}
        missing=${sel.filter((n) => !(items.find((i) => i.name === n) || {}).exists)} onClose=${() => setMigrate(false)} onStarted=${(j) => setFocus(j)} />
      <${EnsureModal} visible=${ensure} sources=${sources} ds=${ds} items=${items} settingsTable=${settingsTable} onClose=${() => setEnsure(false)} onStarted=${(j) => setFocus(j)} />
      <${CommentsModal} visible=${comments} ds=${ds} onClose=${() => setComments(false)} onApplied=${load} />
      <${DsEditModal} value=${edit} onClose=${() => setEdit(null)} onSaved=${reloadSources} />
    </div>`;
  }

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

    if (err) return html`<div className="page"><${Notice} title="读不到字段手册样例" err=${err} /></div>`;
    if (!d || !x) return html`<div className="page"><${Spin} /></div>`;

    // 右栏：媒体（图片 + bbox）
    const percIdx = hp && /^perception\[(\d+)\]/.test(hp) ? Number(hp.match(/^perception\[(\d+)\]/)[1]) : null;
    const imgs = (x.media || []).filter((m) => m.type === 'image' && m.url_path).map((m) => {
      const url = fgGet(x.raw, m.url_path);
      return { m, url, local: d.images[url], ps: x.perception.map((p, i) => ({ p, i })).filter(({ p }) => p.media === m.id) };
    });
    const texts = (x.media || []).filter((m) => m.text_path);

    return html`<div className="page fg">
      <${Card} title=${window.FG_STANDALONE ? '字段手册' : '数据集与样例'} style=${{ flex: 'none' }}
        note="七个数据集的思维链样例（ai-label/2.0）"
        help=${['鼠标移到字段上：看类型、必填、取值和引用关系', '移到左侧连线上：看这条引用的含义', '点 ▸ 折叠', html`样例由 <code>docs/样例/build_standard_samples.py</code> 生成并逐条校验`]}
        sub=${`${d.schema} · ${Object.keys(d.samples).length} 条样例`}
        extra=${html`<${RadioGroup} type="button" value=${task} onChange=${(e) => pick({ task: e.target.value })}>
          ${d.tasks.map((t) => html`<${Radio} key=${t.task} value=${t.task}>${t.task} ${t.name}<//>`)}
        <//>${!window.FG_STANDALONE && html`<a className="sm" href="/api/label/field-guide.html" download title="离线也能看：样例、字段解释、连线、样例图都在一个文件里">下载单页 HTML</a>`}`}>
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
          <${Card} title="连线" sub=${`${drawn.length} 条`} help=${['箭头从「引用方」指向「被引用的字段」', '规则类证据（type = rule）引用的是标注规则条款，不在 JSON 里，不画线']}>
            <div className="fg-legend">
              ${Object.entries(d.link_kinds).map(([k, t]) => {
                const n = allLinks.filter((l) => l.kind === k).length;
                if (!n) return null;
                return html`<label key=${k} className=${off[k] ? 'off' : ''}><${Checkbox} checked=${!off[k]} onChange=${() => setOff((o) => ({ ...o, [k]: !o[k] }))} />
                  <i style=${{ background: FG_COLORS[k] }}></i><span className="t">${t}</span><b>${n}</b></label>`;
              })}
            </div>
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

  // 页面：[名称, 分组, 一句话说明]。分组决定左侧导航的归类，说明显示在页面顶部
  const PAGES = {
    overview: ['总览', '', '核对、图片采集、训练数据的整体进度'],
    review: ['核对', '景区核对', '把客户景区对到携程 POI：快捷键 1–9 保留、Enter 审核完成、S 跳过、←/→ 翻景区'],
    data: ['景区数据', '景区核对', '客户景区表的每个景区：核对状态、保留的携程 POI、图片采集情况，点一行看详情'],
    images: ['图片采集', '景点图片', '已审核景区保留的 POI：进携程主页翻点评，把点评图片写进 MySQL'],
    gallery: ['图片库', '景点图片', '采到的点评图片，按城市 / 景区 / POI 筛选，点开看大图和图片信息'],
    label: ['AI 标注', '训练数据', '五个数据集建标注任务，后台排队跑：CS / GE / NAR 从生成到思维链一套做完，IMG / SEN 直接标注'],
    corpus: ['原始语料', '训练数据', '每个数据集用到的原始资料，只读；缺表去「数据地图 → 补齐缺的表」'],
    guide: ['字段手册', '训练数据', '七个数据集的多模态思维链样例：完整 JSON，鼠标移到字段或连线看解释'],
    jobs: ['任务中心', '系统', '所有后台任务在这里看：采集 / 审核、AI 标注、迁移 / 补表'],
    dmap: ['数据地图', '系统', '工作台用到的全部 39 张表：字段、DDL、阅览数据；补齐缺的表、同步注释、迁移到别的数据源'],
    settings: ['设置', '系统', 'AI 判断、核对、图片采集、浏览器、数据源'],
  };
  const NAV = [
    ['', [['overview', Ic.IconHome]]],
    ['景区核对', [['review', Ic.IconCheckboxTick], ['data', Ic.IconGridView]]],
    ['景点图片', [['images', Ic.IconCamera], ['gallery', Ic.IconGallery]]],
    ['训练数据', [['label', Ic.IconScan], ['corpus', Ic.IconFolderOpen], ['guide', Ic.IconBookStroked]]],
    ['系统', [['jobs', Ic.IconList], ['dmap', Ic.IconServer], ['settings', Ic.IconSetting]]],
  ];

  /** 左侧图标栏：按工作流程分组（组间细线隔开），鼠标停留显示页面名。底部：搜景区、提醒、核对人 */
  function Sidebar({ route, health, follow, onReviewer }) {
    const [kw, setKw] = useState('');
    const alerts = [];
    if (health && health.need_human) alerts.push({ text: `${health.need_human} 个任务需要人工处理（登录 / 验证）`, to: 'jobs' });
    if (follow && follow.paused) alerts.push({ text: `边核对边采集已暂停：${follow.message || '手动暂停'}`, to: 'images' });
    if (health && health.ok === false) alerts.push({ text: `数据库异常：${health.error || ''}`, to: 'overview' });
    const reviewer = (health && health.reviewer) || '';
    const running = health ? (health.current_job ? 1 : 0) + (health.queued || 0) : 0;
    const badge = { jobs: running || null };
    const search = () => { if (kw.trim()) go('data', { q: kw.trim() }); };
    const item = (k, I) => {
      const t = PAGES[k][0];
      return html`<${Tooltip} key=${k} content=${badge[k] ? `${t}（${badge[k]} 个在跑 / 排队）` : t} position="right">
        <a className=${route === k ? 'on' : ''} href=${'#/' + k} aria-label=${t}><${I} />${badge[k] ? html`<b className="badge">${badge[k]}</b>` : ''}</a><//>`;
    };
    const tool = (label, icon) => html`<a aria-label=${label} title=${label}>${icon}</a>`;
    return html`<nav className="side">
      <div className="brand" title="景区 POI 数据工作台"><div className="logo"><${Ic.IconMapPin} /></div></div>
      <div className="nav">
        ${NAV.map(([g, items]) => html`<div key=${g || 'home'} className="grp">
          ${g ? html`<div className="gt"></div>` : ''}
          ${items.map(([k, I]) => item(k, I))}
        </div>`)}
      </div>
      <div className="foot">
        <${Popover} trigger="click" position="rightBottom" content=${html`<div style=${{ padding: 12, width: 300 }}>
            <${Input} value=${kw} onChange=${setKw} onEnterPress=${search} autoFocus showClear placeholder="景区名 / 别名 / 景区ID，回车"
              prefix=${html`<${Ic.IconSearch} style=${{ marginLeft: 6 }} />`} /></div>`}>
          ${tool('搜景区', html`<${Ic.IconSearch} />`)}
        <//>
        <${Popover} trigger="click" position="rightBottom" content=${html`<div style=${{ width: 320, padding: '10px 14px' }}>
            <div style=${{ fontWeight: 600, marginBottom: 4 }}>提醒</div>
            ${alerts.length ? alerts.map((x, i) => html`<div className="alert-item" key=${i} onClick=${() => go(x.to)}>${x.text}</div>`)
              : html`<div className="muted" style=${{ padding: '8px 0' }}>没有需要处理的事项</div>`}</div>`}>
          ${tool(alerts.length ? `提醒（${alerts.length}）` : '提醒', html`<span className="bell"><${Ic.IconBell} />${alerts.length > 0 && html`<i className="dot"></i>`}</span>`)}
        <//>
        <${Dropdown} position="rightBottom" render=${html`<${Dropdown.Menu}>
            <${Dropdown.Title}>${reviewer ? `核对人：${reviewer}` : '还没设置核对人'}<//>
            <${Dropdown.Item} icon=${html`<${Ic.IconUser} />`} onClick=${onReviewer}>设置核对人<//>
            <${Dropdown.Item} icon=${html`<${Ic.IconDownload} />`} onClick=${() => window.open('/api/export.csv')}>导出核对结果 CSV<//>
            <${Dropdown.Item} icon=${html`<${Ic.IconFile} />`} onClick=${() => window.open('/docs')}>接口文档<//>
          <//>`}>
          <a className="me" aria-label="核对人" title=${reviewer ? `核对人：${reviewer}` : '设置核对人'}><${Avatar} size="extra-small" style=${{ background: 'linear-gradient(135deg,#8b6cff,#e0703a)', flex: 'none' }}>
            ${reviewer ? reviewer.slice(0, 1) : html`<${Ic.IconUser} />`}<//></a>
        <//>
      </div>
    </nav>`;
  }

  /** 页面顶部：所在分组 › 页面名 + 这页做什么 */
  function PageHead({ route }) {
    const [t, , d] = PAGES[route];
    return html`<div className="phead"><h2>${t}</h2>${d && html`<${Help} text=${d} />`}<div className="phead-x" id="phead-x"></div></div>`;
  }

  /** 页面级控件（切数据集 / 视图、主按钮）放进页面标题那一行，不再单独占一张卡片 */
  function HeadExtra({ children }) {
    const [el, setEl] = useState(null);
    useEffect(() => { setEl(document.getElementById('phead-x')); }, []);
    return el ? ReactDOM.createPortal(children, el) : null;
  }

  function ReviewerModal({ visible, current, onClose, onSaved }) {
    const [v, setV] = useState(current || '');
    useEffect(() => { if (visible) setV(current || ''); }, [visible]); // eslint-disable-line
    const save = async () => {
      try {
        const prefs = await post('/api/rpc/prefs', { reviewer: v.trim() });
        window.dispatchEvent(new CustomEvent('hq:prefs', { detail: { reviewer: prefs.reviewer } }));
        say.ok('核对人已保存'); onSaved(); onClose();
      } catch (e) { say.err(e, '保存失败'); }
    };
    return html`<${Modal} title="设置核对人" visible=${visible} onOk=${save} onCancel=${onClose} okText="保存" cancelText="取消" width=${420}>
      <${Input} value=${v} onChange=${setV} placeholder="写入审核记录的 reviewer 字段" onEnterPress=${save} autoFocus />
    <//>`;
  }

  // ------------------------------------------------------------ 应用
  function App() {
    const { path, query } = useHash();
    const TD_LT = { cs: 'cs', eval: 'ge', narr: 'nar' };
    useEffect(() => {
      if (path === 'td') go('label', { ds: TD_LT[query.ds] || 'cs', view: 'results', q: query.sid || '' });
      if (path === 'label' && query.view === 'corpus') { const { view, ...rest } = query; go('corpus', rest); } // 旧链接：原始语料原来在 AI 标注里
    }, [path, query.view]); // eslint-disable-line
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
    else if (route === 'label') page = html`<${LabelPage} ...${props} />`;
    else if (route === 'corpus') page = html`<${CorpusPage} ...${props} />`;
    else if (route === 'guide') page = html`<${FieldGuidePage} ...${props} />`;
    else if (route === 'dmap') page = html`<${DataMapPage} ...${props} />`;
    else if (route === 'settings') page = html`<${SettingsPage} refreshHealth=${refreshHealth} />`;
    useEffect(() => { document.title = `${PAGES[route][0]} · 景区 POI 数据工作台`; }, [route]);
    return html`<div className="frame">
      <${Sidebar} route=${route} health=${health} follow=${follow} onReviewer=${() => setRv(true)} />
      <div className="main">
        ${route !== 'overview' && html`<${PageHead} route=${route} />`}
        <div className="content">
          <${ReviewPage} visible=${route === 'review'} ...${props} />
          ${page}
        </div>
      </div>
      <${LtEditHost} cities=${cities} />
      <${ReviewerModal} visible=${rv} current=${health && health.reviewer} onClose=${() => setRv(false)} onSaved=${refreshHealth} />
    </div>`;
  }

  ReactDOM.createRoot(document.getElementById('root')).render(html`<${App} />`);
})();
