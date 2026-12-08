'use strict';

const CUSTOM_SINGLE_STATUS_URL = 'reports/custom-single-candidates.json';
const CONFIG_INDEX_URL = 'configs.json';
// The slim index carries only the five fields the UI reads; the full evidence
// report stays available as a fallback for older deployments.
const PROBE_STATUS_URL = 'probe-status.json';
const PROBE_REPORT_URL = 'probe-report.json';
const VERIFICATION_URL = 'reports/verification-report.json';
const UPSTREAM_URL = 'reports/upstream-changes.json';

const CATALOGS = [
  { file: 'catalog/vod-single.json', category: 'vod-single' },
  { file: 'catalog/vod-multi.json', category: 'vod-multi' },
  { file: 'catalog/live.json', category: 'live' },
  { file: 'catalog/epg.json', category: 'epg' },
  { file: 'catalog/magnet.json', category: 'search' },
  { file: 'catalog/search.json', category: 'search' },
  { file: 'catalog/apps.json', category: 'apps' },
  { file: 'catalog/tools.json', category: 'tools' },
  { file: 'catalog/online.json', category: 'online' },
];

const IMPORTABLE = new Set(['vod-single', 'vod-multi', 'live', 'epg']);
const WEB_ONLY = new Set(['online', 'search', 'apps', 'tools']);
const CONFIG_INDEX_IDS = new Set(['tvapi-plus-custom-single', 'xiaoma-tvbox-config']);
const CATEGORY_ORDER = {
  'vod-single': 0, 'vod-multi': 1, live: 2, epg: 3, search: 4,
  apps: 5, tools: 6, online: 7,
};

// Files this repo builds and publishes itself. They are listed inside the catalog
// category they belong to rather than in a section of their own; they carry no
// upstream rating or probe result because neither applies to them.
const OWN_SOURCES = [
  {
    id: 'tvapi-007',
    path: 'subscriptions/007.json',
    category: 'vod-multi',
    format: 'tvbox-multi',
    name: { zh: '007 多仓', en: '007 multi-source' },
    notes: {
      zh: '四个上游聚合去重后逐仓抓取，type-3 站点连同 spider jar 原样透传，每日重建。含未验证条目，能不能播要自己试。',
      en: 'Deduped from four upstreams and crawled repo by repo, with type-3 sites and their spider jar passed through; rebuilt daily. Some entries are unverified.',
    },
  },
  {
    id: 'tvapi-live-m3u',
    path: 'my-live.m3u',
    category: 'live',
    format: 'm3u',
    name: { zh: '自定义直播源 M3U', en: 'Custom live playlist M3U' },
    notes: {
      zh: '频道集合固定，优先采用当日解码成功的地址；两种都取不到时保留种子地址并标为 seed-only。',
      en: 'A fixed channel set that prefers addresses decoded today; when neither works the seed address is kept and marked seed-only.',
    },
  },
  {
    id: 'tvapi-live-txt',
    path: 'my-live.txt',
    category: 'live',
    format: 'txt',
    name: { zh: '自定义直播源 TXT', en: 'Custom live playlist TXT' },
    notes: {
      zh: '与 M3U 是同一份频道清单的 TXT 写法，供只认「频道名,地址」格式的客户端使用。',
      en: 'The same channel list as the M3U, in the "name,url" TXT form for clients that only read that.',
    },
  },
];

function ownEntries() {
  return OWN_SOURCES.map((item) => ({
    id: item.id,
    name: item.name[lang],
    url: new URL(item.path, window.location.href).href,
    format: item.format,
    source: 'https://github.com/hnnwb/tvapi_plus',
    notes: item.notes[lang],
    _category: item.category,
    _own: true,
  }));
}

const STAR_PATH = 'M8 .9l2.1 4.4 4.8.7-3.5 3.4.8 4.8L8 11.9l-4.2 2.3.8-4.8L1.1 6l4.8-.7z';
const STAR_DEFS = `<svg class="star-defs" aria-hidden="true" width="0" height="0" focusable="false"><defs><linearGradient id="star-half"><stop offset="50%" style="stop-color:var(--star)"/><stop offset="50%" style="stop-color:var(--star-track)"/></linearGradient></defs></svg>`;

const TEXT = {
  zh: {
    navCatalog: '全部资源', navVerification: '检测',
    heroEyebrow: '配置 · 直播 · EPG · 磁力/BT/网盘/字幕 · 在线站 · 应用 · 开源',
    heroTitle: '资源索引',
    heroSub: '列表按检测结果与上游星级排序：能取到的、星多的排前面。星级来自上游自评，检测结果只说明当时能不能取到。',
    explore: '开始浏览', openIndex: '配置索引 JSON',
    ownTag: '本站生成', ownTagTitle: '由本站流水线生成并随部署发布，不计入第三方检测',
    statTotal: '目录条目', statReachable: '最近一次可达', statRated: '带上游星级', statChecked: '检测时间',
    statusTitle: '运行状态', statusReach: '可达 / 条目', statusRated: '星级覆盖', statusChecked: '上次检测',
    colName: '名称 / 来源', colRating: '星级', colState: '状态',
    themeToLight: '切换到浅色', themeToDark: '切换到深色',
    listEyebrow: '检测 · 排序',
    listTitle: '全部资源',
    allCategories: '全部', single: '单仓源', multi: '多仓源', live: '直播源', epg: 'EPG 节目单/台标',
    searchSites: '磁力/BT/网盘/字幕', onlineSites: '在线站', apps: '应用', tools: '开源项目', via: '来源',
    searchLabel: '搜索资源', searchPlaceholder: '搜索名称、来源',
    result: (shown, total) => `显示 ${shown} / ${total} 条`,
    loadMore: (rest) => `再显示 60 条（还有 ${rest} 条）`,
    showAll: (total) => `全部展开（${total} 条）`,
    hintAll: '单仓、多仓、直播和 XMLTV 节目单可复制到兼容客户端；台标库是频道图片索引，不是节目单。磁力/BT/网盘/字幕与在线站在浏览器使用；应用和开源项目附简介。分类内按检测结果、星级和名称排序。',
    hintImportable: '这一类可以直接复制链接、在客户端里导入。检测只说明当时能取到，不代表能播放。',
    hintEpg: '节目单 XMLTV 可复制到支持 EPG 的客户端；台标库只是频道标识与图片链接索引，并非节目单。台标版权与客户端匹配需另行核实。',
    hintWeb: '这一类是在浏览器里用的站点，不是 TVBox 配置，复制到客户端不会生效。',
    hintApps: '每个应用附一行用途简介；条目指向项目仓库、发布页或下载页，支持平台另行标明。GitHub 星标是热度，不是质量保证。',
    hintTools: '每个开源项目附一行用途简介；链接指向上游项目仓库。GitHub 星标是热度，不代表实测质量。',
    ratedAs: '上游自评', starsTitle: 'GitHub 星标；是热度，不是评分，各行注明实读日期',
    ratedNone: '无星级',
    removed: '上游已移除',
    emptyText: '当前分类没有条目。',
    noResults: '没有匹配的条目。',
    verifyTitle: '检测记录', verifyLead: '检测只回答“当时能不能取到、取到的是不是那个格式”。它不证明能导入，也不证明能播放。',
    testsLabel: '自动化测试通过', ratingsLabel: '星级：上游自评转载', clientNotTested: '客户端实播：未验证', true4kNotTested: '真实 4K：未验证',
    checkPassed: '通过', checkFailed: '失败', checkNotTested: '未测试',
    rulesTitle: '收录规则',
    upstreamTitle: '上游变动',
    upstreamLead: '两次定时检查之间，两个上游清单改了哪些条目。被改掉地址的已自动跟随，旧地址留作备用；新加的已收录，上游删掉的只报告、仍留在页面上。',
    upstreamChanged: '地址变更，已跟随', upstreamRenamed: '改名', upstreamAdded: '上游新加，已收录', upstreamRemoved: '上游已删，仍在发布', upstreamNone: '上一次检查以来，上游没有变化。', upstreamOld: '原', upstreamProbe: '探测', upstreamReported: '仅报告',
    rule1Title: '来源可回溯', rule1Text: '每条都记上游出处与许可说明。不镜像、不重发第三方配置。',
    rule2Title: '星级是上游自评', rule2Text: '星级原样转载自上游，附检查日期；本仓库没有实测，也不替上游背书。',
    rule3Title: '不冒充实测', rule3Text: '没有客户端实播证据的条目，不会被标成“已测试”或“优质”。',
    footNote: '条目链接指向上游，版权归原作者；星级与检测结果都不构成可用性保证。',
    copy: '复制', copied: '已复制', copyFailed: '复制失败', open: '打开', details: '详情',
    probeOk: '检测通过', probeFail: '检测失败', probeStale: '上次通过', noProbe: '未检测',
    lastSuccess: (d) => `上次通过 ${d}`,
    category: {
      'vod-single': '单仓源', 'vod-multi': '多仓源', live: '直播源', epg: 'EPG 节目单/台标', search: '磁力/BT/网盘/字幕', apps: '应用',
      tools: '开源项目', online: '在线影视站',
    },
    loadError: '目录文件读取失败，请刷新重试。',
  },
  en: {
    navCatalog: 'All resources', navVerification: 'Checks',
    heroEyebrow: 'Configs · Live · EPG · Magnet / BT / Cloud / Subs · Streaming sites · Apps · Open source',
    heroTitle: 'Resource index',
    heroSub: 'The list is ordered by check result, then by upstream stars: reachable and well-rated first. Stars are the upstream self-assessment; a check only says the URL answered.',
    explore: 'Start browsing', openIndex: 'Config index JSON',
    ownTag: 'Built here', ownTagTitle: 'Produced by this repo\'s own pipeline and shipped with each deploy; not part of the third-party probe',
    statTotal: 'Catalog entries', statReachable: 'Reachable last check', statRated: 'With upstream stars', statChecked: 'Checked',
    statusTitle: 'System status', statusReach: 'Reachable / total', statusRated: 'With stars', statusChecked: 'Last check',
    colName: 'Name / source', colRating: 'Rating', colState: 'State',
    themeToLight: 'Switch to light', themeToDark: 'Switch to dark',
    listEyebrow: 'Checks · order',
    listTitle: 'All resources',
    allCategories: 'All', single: 'Single-source', multi: 'Multi-source', live: 'Live sources', epg: 'EPG / guide & logos',
    searchSites: 'Magnet / BT / Cloud / Subs', onlineSites: 'Streaming sites', apps: 'Apps', tools: 'Open source', via: 'via',
    searchLabel: 'Search resources', searchPlaceholder: 'Search name or source',
    result: (shown, total) => `Showing ${shown} of ${total}`,
    loadMore: (rest) => `Show 60 more (${rest} left)`,
    showAll: (total) => `Show all ${total}`,
    hintAll: 'Single/multi configs, live playlists and XMLTV guides can be copied into compatible clients; a logo library is an image index, not a programme guide. Magnet/BT/cloud/subtitle and streaming entries are browser sites; apps and open-source projects include short descriptions. Items sort by check, rating, then name.',
    hintImportable: 'Copy the link and import it in a client. A passing check only means it answered once, not that it plays.',
    hintEpg: 'XMLTV guides can be copied into compatible clients. A logo library is only an index of channel identifiers and image URLs, not a programme guide; image rights and client matching need separate review.',
    hintWeb: 'This category is used in a browser. These are not TVBox configs and will not work when imported.',
    hintApps: 'Each app includes a one-line purpose summary. Links point to its repository, release or download page; supported platforms are listed separately. GitHub stars indicate popularity, not quality.',
    hintTools: 'Each open-source project includes a one-line purpose summary and links to its upstream repository. GitHub stars indicate popularity, not tested quality.',
    ratedAs: 'upstream', ratedNone: 'No rating', removed: 'Removed upstream', starsTitle: 'GitHub stars; popularity, not a rating, each row states its read date',
    emptyText: 'No entries in this category.',
    noResults: 'No matching entries.',
    verifyTitle: 'Check log', verifyLead: 'A check answers one question: did it answer, and was the body the expected format. It does not prove import or playback.',
    testsLabel: 'Automated tests passed', ratingsLabel: 'Stars: upstream self-assessment', clientNotTested: 'Client playback: not verified', true4kNotTested: 'True 4K: not verified',
    checkPassed: 'Passed', checkFailed: 'Failed', checkNotTested: 'Not tested',
    upstreamTitle: 'Upstream changes', upstreamLead: 'What the two upstream lists changed since the last scheduled check. Links upstream repointed were followed and the old address kept as a fallback; new rows are included, rows upstream dropped are only reported and stay published.',
    upstreamChanged: 'Address changed, followed', upstreamRenamed: 'Renamed', upstreamAdded: 'New upstream, now included', upstreamRemoved: 'Gone upstream, still published', upstreamNone: 'No upstream changes since the last check.', upstreamOld: 'was', upstreamProbe: 'probe', upstreamReported: 'reported only',
    rulesTitle: 'Inclusion rules',
    rule1Title: 'Traceable source', rule1Text: 'Every row records its upstream and licence note. Nothing is mirrored or republished.',
    rule2Title: 'Stars are upstream', rule2Text: 'Ratings are republished untouched with their check date. This project measured none of them and does not vouch for them.',
    rule3Title: 'No faked testing', rule3Text: 'Without client playback evidence, a row is never labelled tested or recommended.',
    footNote: 'Links point upstream; rights stay with their owners. Neither stars nor checks guarantee availability.',
    copy: 'Copy', copied: 'Copied', copyFailed: 'Copy failed', open: 'Open', details: 'Details',
    probeOk: 'Check passed', probeFail: 'Check failed', probeStale: 'Passed earlier', noProbe: 'Not checked',
    lastSuccess: (d) => `passed ${d}`,
    category: {
      'vod-single': 'Single-source', 'vod-multi': 'Multi-source', live: 'Live sources', epg: 'EPG / guide & logos',
      search: 'Magnet / BT / Cloud / Subs', apps: 'Apps',
      tools: 'Open source', online: 'Streaming sites',
    },
    loadError: 'Catalog files failed to load. Please refresh.',
  },
};

let entries = [];
let probeReport = null;
let probeIndex = new Map();
let verificationReport = null;
let upstreamReport = null;
let candidateCount = 0;
let lang = localStorage.getItem('tvapi-language') || (navigator.language.toLowerCase().startsWith('zh') ? 'zh' : 'en');
let activeCategory = 'all';
// 252 rows of stacked cards is a very long scroll on a phone, so render in pages.
const PAGE_SIZE = 60;
let visibleLimit = PAGE_SIZE;

function t() { return TEXT[lang]; }

const THEME_KEY = 'tvapi-theme';
const THEME_COLORS = { dark: '#08090b', light: '#ffffff' };

function currentTheme() {
  return document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = THEME_COLORS[theme];
  const button = document.getElementById('theme-toggle');
  if (button) {
    const label = theme === 'dark' ? t().themeToLight : t().themeToDark;
    button.setAttribute('aria-label', label);
    button.title = label;
  }
}

function escapeHTML(value) {
  return String(value ?? '').replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
}

function safeHref(value) {
  try {
    const url = new URL(value);
    return url.protocol === 'http:' || url.protocol === 'https:' ? url.href : null;
  } catch {
    return null;
  }
}

function formatDate(value, withTime = false) {
  if (!value) return null;
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return null;
  return date.toLocaleDateString(lang === 'zh' ? 'zh-CN' : 'en-US',
    withTime ? { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' } : { month: 'short', day: 'numeric' });
}

function probeFor(id) {
  // A linear find() here ran once per rendered row (O(n^2) over 263 entries).
  return probeIndex.get(id) || null;
}

function probeChip(entry) {
  if (entry._own) return `<span class="chip chip--own" title="${escapeHTML(t().ownTagTitle)}">${escapeHTML(t().ownTag)}</span>`;
  const probe = probeFor(entry.id);
  if (!probe) return `<span class="chip">${escapeHTML(t().noProbe)}</span>`;
  const date = formatDate(probe.status === 'ok' ? (probe.last_success_at || probe.checked_at) : probe.last_success_at);
  if (probe.status === 'ok') {
    return `<span class="chip chip--ok">${escapeHTML(t().probeOk)}${date ? ` · ${escapeHTML(date)}` : ''}</span>`;
  }
  if (probe.stale && date) {
    return `<span class="chip chip--stale">${escapeHTML(t().probeStale)} · ${escapeHTML(date)}</span>`;
  }
  if (date) {
    return `<span class="chip chip--fail">${escapeHTML(t().probeFail)}</span><span class="chip">${escapeHTML(t().lastSuccess(date))}</span>`;
  }
  return `<span class="chip chip--fail">${escapeHTML(t().probeFail)}</span>`;
}

function displayHost(value) {
  try {
    return new URL(value).hostname.replace(/^www\./, '');
  } catch {
    return '';
  }
}

function starRow(average) {
  if (typeof average !== 'number' || !Number.isFinite(average)) return '';
  const rounded = Math.round(Math.max(0, Math.min(5, average)) * 2) / 2;
  let stars = '';
  for (let index = 1; index <= 5; index += 1) {
    const fill = rounded >= index ? 'star' : rounded >= index - 0.5 ? 'star star--half' : 'star star--empty';
    const paint = fill === 'star star--half' ? 'url(#star-half)' : undefined;
    stars += `<svg class="${fill}" viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="${STAR_PATH}"${paint ? ` fill="${paint}"` : ''}/></svg>`;
  }
  const label = `${average.toFixed(2)} / 5`;
  return `<span class="stars" title="${escapeHTML(`${t().ratedAs} ${label}`)}" aria-label="${escapeHTML(`${t().ratedAs} ${label}`)}">${stars}</span><span class="rating-num">${escapeHTML(average.toFixed(1))}</span>`;
}

// Removed entries keep their record but must never rank as if still recommended.
function isRemoved(entry) {
  return entry.rating?.status === 'removed';
}

// The note carries the count verbatim; the row shows it as a chip so popularity is visible
// without opening the note. GitHub has no star count for anything but a repository.
function starsOf(entry) {
  const match = /GitHub 星标 ([0-9.]+k?)/.exec(entry.notes || '');
  return match ? match[1] : '';
}

// Clients only: what the row's note says about systems, pulled out so it is visible without
// opening the row. Blank when the note never established one.
function platformOf(entry) {
  const match = /平台：([^。]+)。/.exec(entry.notes || '');
  // The chip carries only the systems; the note keeps the provenance behind them.
  return match ? match[1].trim() : '';
}

function formatLabel(entry) {
  if (entry.format === 'epg-xml') return lang === 'zh' ? 'XMLTV 节目单' : 'XMLTV guide';
  if (entry.format === 'logo-library') return lang === 'zh' ? '台标索引' : 'Logo index';
  return entry.format;
}

function descriptionOf(entry) {
  if (entry._own) return String(entry.notes || '').trim();
  if (entry.format === 'logo-library') {
    return lang === 'zh'
      ? '频道与台标图片 URL 的 JSON 索引；不是节目单，也不代表各图片均可自由复用。'
      : 'JSON index of channels and logo image URLs; not a programme guide, and image reuse rights may vary.';
  }
  const notes = String(entry.notes || '').trim();
  if (entry._category === 'apps') {
    const app = notes.match(/上游列表收录：(.+?)(?= 平台：| GitHub 星标 | 已停更| 已归档|$)/);
    if (app) return app[1].replace(/[。；;]+$/, '');
    const upstream = notes.match(/^(.+?)(?=\.? Upstream self-assessment|\.? status:| 下载页；| 平台：| GitHub 星标 |$)/);
    if (upstream) return upstream[1].replace(/^Upstream description:\s*/, '').replace(/[。；;.]+$/, '');
  }
  if (entry._category === 'tools') {
    const tool = notes.match(/(?:^|\s)Upstream description:\s*(.+?)(?=\. Upstream self-assessment|\. status:| Source repository reference| GitHub 星标 |$)/);
    if (tool) return tool[1].replace(/[。；;.]+$/, '');
  }
  return '';
}

function ratingOf(entry) {
  if (isRemoved(entry)) return null;
  return entry.rating && typeof entry.rating.average === 'number' ? entry.rating.average : null;
}

// An upstream entry reused across devices is the same source, not a second one.
function dedupe(list) {
  const seen = new Set();
  return list.filter((entry) => {
    const key = String(entry.url).replace(/^https?:\/\//, '').replace(/\/+$/, '').toLowerCase();
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function sortEntries(list, probeIds) {
  return list.slice().sort((a, b) => {
    // Files this repo publishes itself sit at the top of their category: they are
    // the ones that always exist, and they have no probe/rating to rank by.
    const own = Number(Boolean(b._own)) - Number(Boolean(a._own));
    if (own) return own;
    const passed = Number(probeIds.has(b.id)) - Number(probeIds.has(a.id));
    if (passed) return passed;
    const rated = (ratingOf(b) ?? -1) - (ratingOf(a) ?? -1);
    if (rated) return rated;
    return String(a.name).localeCompare(String(b.name), 'zh-Hans-CN');
  });
}

function actionsFor(entry) {
  const href = safeHref(entry.url);
  if (!href) return '';
  const copy = entry.format === 'logo-library' ? ''
    : `<button class="act" type="button" data-copy-url="${escapeHTML(entry.url)}">${escapeHTML(t().copy)}</button>`;
  const open = `<a class="act act--fill" href="${escapeHTML(href)}" target="_blank" rel="noreferrer" title="${escapeHTML(`${t().open}: ${entry.name}`)}">${escapeHTML(t().open)}</a>`;
  return copy + open;
}

function renderRow(entry) {
  const href = safeHref(entry.url);
  const average = ratingOf(entry);
  const platform = platformOf(entry);
  const stars = starsOf(entry);
  const description = descriptionOf(entry);
  const rating = isRemoved(entry)
    ? `<span class="chip chip--removed">${escapeHTML(t().removed)}</span>`
    : entry._own ? ''
      : average === null ? `<span class="rating-num">${escapeHTML(t().ratedNone)}</span>` : starRow(average);
  const sourceHref = safeHref(entry.source);
  const sourceHost = displayHost(entry.source);
  // Repeating the aggregator URL on every imported row is noise; name it once, short.
  const source = sourceHref && sourceHost && sourceHost !== displayHost(entry.url)
    ? `<span class="chip chip--source">${escapeHTML(t().via)} <a href="${escapeHTML(sourceHref)}" target="_blank" rel="noreferrer">${escapeHTML(sourceHost)}</a></span>`
    : '';
  const name = href
    ? `<a class="row-name" href="${escapeHTML(href)}" target="_blank" rel="noreferrer">${escapeHTML(entry.name)}</a>`
    : `<span class="row-name">${escapeHTML(entry.name)}</span>`;
  return `<article class="row">
    <div class="row-main">
      <div class="row-line">
        ${name}
        <span class="row-host">${escapeHTML(displayHost(entry.url))}</span>
      </div>
      ${description ? `<p class="row-description">${escapeHTML(description)}</p>` : ''}
      <div class="row-tags">
        <span class="chip">${escapeHTML(t().category[entry._category] || entry._category)}</span>
        <span class="chip">${escapeHTML(formatLabel(entry))}</span>
        ${platform ? `<span class="chip chip--platform">${escapeHTML(platform)}</span>` : ''}
        ${stars ? `<span class="chip chip--stars" title="${escapeHTML(t().starsTitle)}">★ ${escapeHTML(stars)}</span>` : ''}
        ${source}
      </div>
    </div>
    <div class="row-meta">
      <div class="row-rating">${rating}</div>
      <div class="row-state">${probeChip(entry)}</div>
    </div>
    <div class="row-actions">${actionsFor(entry)}</div>
  </article>`;
}

function reachableIds() {
  const ids = new Set(entries.map((entry) => entry.id));
  return new Set((probeReport?.probes || [])
    .filter((probe) => probe.status === 'ok' && ids.has(probe.id)).map((probe) => probe.id));
}

function applyLanguage() {
  document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en';
  document.querySelectorAll('[data-i18n]').forEach((node) => {
    const value = t()[node.dataset.i18n];
    if (typeof value === 'string') node.textContent = value;
  });
  document.getElementById('search').placeholder = t().searchPlaceholder;
  document.getElementById('language-toggle').textContent = lang === 'zh' ? 'EN' : '中文';
  document.getElementById('language-toggle').setAttribute('aria-label', lang === 'zh' ? 'Switch language' : '切换语言');
  document.title = lang === 'zh' ? 'TVBox 资源索引' : 'TVBox resource index';
  applyTheme(currentTheme());
  if (verificationReport) renderVerification(verificationReport);
  if (upstreamReport) renderUpstream(upstreamReport);
  render();
}

function currentVisible() {
  const query = document.getElementById('search').value.trim().toLowerCase();
  return sortEntries(dedupe(entries.filter((entry) => {
    if (activeCategory !== 'all' && entry._category !== activeCategory) return false;
    if (!query) return true;
    return `${entry.name} ${entry.format} ${entry.source} ${entry.notes || ''} ${entry.url}`.toLowerCase().includes(query);
  })), reachableIds());
}

function reduceMotion() {
  return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
}

// 数字滚动：只在值真的变了时播放，避免每次输入筛选都重跑动画。
function setNumber(id, value) {
  const node = document.getElementById(id);
  if (!node) return;
  const next = String(value);
  if (node.textContent === next) return;
  const from = Number.parseInt(node.textContent, 10);
  if (reduceMotion() || !Number.isFinite(from) || from === value) {
    node.textContent = next;
    return;
  }
  const started = performance.now();
  const step = (now) => {
    const k = Math.min(1, (now - started) / 520);
    const eased = 1 - (1 - k) ** 3;
    node.textContent = String(Math.round(from + (value - from) * eased));
    if (k < 1) requestAnimationFrame(step);
    else node.textContent = next;
  };
  requestAnimationFrame(step);
}

// 可达率环形表：周长 2π·27 ≈ 169.6。
function setReach(passed, total) {
  const pct = total > 0 ? Math.round((passed / total) * 100) : 0;
  const ring = document.getElementById('reach-ring');
  if (ring) ring.style.strokeDashoffset = String(169.6 * (1 - pct / 100));
  const label = document.getElementById('reach-pct');
  if (label) label.textContent = `${pct}%`;
  setNumber('meter-passed', passed);
  setNumber('meter-total', total);
}

function render() {
  const visible = currentVisible();
  const passed = reachableIds();
  const totalUnique = new Set(entries.map((entry) => entry.url)).size;
  setNumber('total-count', totalUnique);
  setNumber('verified-count', passed.size);
  setNumber('rated-count', dedupe(entries.filter((entry) => ratingOf(entry) !== null)).length);
  setReach(passed.size, totalUnique);
  document.getElementById('checked-at').textContent = formatDate(probeReport?.generated_at, true) || '—';
  const shown = visible.slice(0, visibleLimit);
  document.getElementById('result-count').textContent = visible.length > shown.length
    ? t().result(shown.length, visible.length)
    : t().result(visible.length, totalUnique);
  document.getElementById('tab-hint').textContent = activeCategory === 'all'
    ? t().hintAll
    : activeCategory === 'apps' ? t().hintApps
      : activeCategory === 'tools' ? t().hintTools
        : activeCategory === 'epg' ? t().hintEpg
          : IMPORTABLE.has(activeCategory) ? t().hintImportable : t().hintWeb;
  document.getElementById('catalog-list').innerHTML = shown.map(renderRow).join('');
  const footer = document.getElementById('list-footer');
  const more = document.getElementById('load-more');
  const rest = visible.length - shown.length;
  footer.hidden = rest <= 0;
  if (rest > 0) {
    more.textContent = rest <= PAGE_SIZE ? t().showAll(visible.length) : t().loadMore(rest);
    more.dataset.rest = String(rest);
  }
  document.getElementById('empty-state').hidden = entries.length !== 0;
  document.getElementById('empty-state').querySelector('p').textContent = t().emptyText;
  document.getElementById('no-results').textContent = t().noResults;
  document.getElementById('no-results').hidden = entries.length === 0 || visible.length !== 0;
  document.querySelectorAll('.tab').forEach((tab) => {
    const active = tab.dataset.category === activeCategory;
    tab.classList.toggle('is-active', active);
    tab.setAttribute('aria-selected', active ? 'true' : 'false');
  });
  document.querySelectorAll('[data-count-for]').forEach((counter) => {
    const key = counter.dataset.countFor;
    counter.textContent = String(new Set(entries.filter((entry) => key === 'all' || entry._category === key).map((entry) => entry.url)).size);
  });
}

function upstreamRow(item, kind) {
  const name = escapeHTML(item.after?.name || item.name || item.id);
  const before = item.before ? `<span class="upstream-was">${escapeHTML(t().upstreamOld)} ${escapeHTML(item.before.url)}</span>` : '';
  const probe = item.probe ? `<span class="chip ${item.probe.status === 'ok' ? 'chip--ok' : 'chip--fail'}">${escapeHTML(t().upstreamProbe)}: ${escapeHTML(item.probe.status === 'ok' ? t().checkPassed : t().checkFailed)}</span>` : '';
  const note = item.action && item.action.includes('reported') ? `<span class="chip">${escapeHTML(t().upstreamReported)}</span>` : '';
  return `<article class="upstream-item"><div><span class="upstream-name">${name}</span> ${before}</div><div class="row-meta">${probe}${note}</div></article>`;
}

function renderUpstream(report) {
  const groups = [
    [t().upstreamChanged, (report.changed || []).filter((item) => item.before && item.before.url !== item.after.url), 'changed'],
    [t().upstreamRenamed, (report.changed || []).filter((item) => !item.before || item.before.url === item.after.url), 'renamed'],
    [t().upstreamAdded, report.added || [], 'added'],
    [t().upstreamRemoved, report.removed || [], 'removed'],
  ];
  const sections = groups.filter(([, items]) => items.length).map(([title, items, kind]) =>
    `<div class="upstream-group"><h3>${escapeHTML(title)} <span class="upstream-count">${items.length}</span></h3>${items.map((item) => upstreamRow(item, kind)).join('')}</div>`);
  document.getElementById('upstream-groups').innerHTML = sections.join('')
    || `<p class="block-lead">${escapeHTML(t().upstreamNone)}</p>`;
  const date = new Date(report.generated_at);
  document.getElementById('upstream-date').textContent = Number.isNaN(date.valueOf())
    ? '—'
    : date.toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US', { dateStyle: 'medium', timeStyle: 'short' });
  document.getElementById('upstream').hidden = false;
}

function renderVerification(report) {
  const date = new Date(report.generated_at);
  document.getElementById('verification-date').textContent = Number.isNaN(date.valueOf())
    ? '—'
    : date.toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US', { dateStyle: 'medium', timeStyle: 'short' });
  const summary = report.summary || {};
  document.getElementById('verification-summary').innerHTML = [
    `<span>${escapeHTML(t().testsLabel)}: ${Number(summary.local_unit_tests_passed) || 0}</span>`,
    `<span>${escapeHTML(t().ratingsLabel)}</span>`,
    `<span>${escapeHTML(t().clientNotTested)}</span>`,
    `<span>${escapeHTML(t().true4kNotTested)}</span>`,
  ].join('');
  const labels = { passed: t().checkPassed, failed: t().checkFailed, 'not-tested': t().checkNotTested };
  document.getElementById('verification-list').innerHTML = (report.checks || []).map((check) => {
    const title = lang === 'zh' ? check.subject_zh : check.subject;
    const method = lang === 'zh' ? check.method_zh : check.method;
    return `<article class="verification-item">
      <div class="verification-item-head">
        <h3>${escapeHTML(title)}</h3>
        <span class="status status-${escapeHTML(check.status)}">${escapeHTML(labels[check.status] || labels['not-tested'])}</span>
      </div>
      <p>${escapeHTML(method)}</p>
      <small>${escapeHTML(check.snapshot)} · ${escapeHTML(check.kind)}</small>
      <p class="limit">${escapeHTML(check.limitations)}</p>
    </article>`;
  }).join('');
}

async function fetchProbe() {
  const slim = await fetch(PROBE_STATUS_URL, { cache: 'no-store' }).catch(() => null);
  if (slim?.ok) return slim;
  return fetch(PROBE_REPORT_URL, { cache: 'no-store' }).catch(() => null);
}

async function loadData() {
  try {
    const [catalogs, probeResponse, verificationResponse, candidateResponse, indexResponse, upstreamResponse] = await Promise.all([
      Promise.all(CATALOGS.map(async ({ file, category }) => {
        const response = await fetch(file, { cache: 'no-store' });
        if (!response.ok) throw new Error(`${file}: HTTP ${response.status}`);
        const data = await response.json();
        if (!Array.isArray(data)) throw new Error(`${file}: expected array`);
        return data.map((entry) => ({ ...entry, _category: category }));
      })),
      fetchProbe(),
      fetch(VERIFICATION_URL, { cache: 'no-store' }).catch(() => null),
      fetch(CUSTOM_SINGLE_STATUS_URL, { cache: 'no-store' }).catch(() => null),
      fetch(CONFIG_INDEX_URL, { cache: 'no-store' }).catch(() => null),
      fetch(UPSTREAM_URL, { cache: 'no-store' }).catch(() => null),
    ]);
    entries = catalogs.flat().concat(ownEntries());
    if (indexResponse?.ok) {
      const configIndex = await indexResponse.json();
      const indexed = (configIndex.configs || [])
        .filter((item) => CONFIG_INDEX_IDS.has(item.id))
        .map((item) => ({
          id: item.id,
          name: item.name,
          url: item.url,
          format: 'tvbox-json',
          source: item.source || 'configs.json',
          notes: item.id === 'tvapi-plus-custom-single'
            ? (lang === 'zh' ? '自建单仓候选，由历史结构解析去重生成；未实播。' : 'Self-built single candidate deduplicated from structural parses; not playback tested.')
            : (lang === 'zh' ? '上游单仓入口，未实播。' : 'Upstream single config entry; not playback tested.'),
          _category: 'vod-single',
          _displayOrder: Number(item.display_order) || 10,
        }));
      const indexedIds = new Set(indexed.map((item) => item.id));
      entries = entries.filter((item) => !indexedIds.has(item.id)).concat(indexed);
    }
    entries.sort((a, b) => (CATEGORY_ORDER[a._category] ?? 99) - (CATEGORY_ORDER[b._category] ?? 99)
      || (a._displayOrder ?? 0) - (b._displayOrder ?? 0)
      || String(a.name).localeCompare(String(b.name), 'zh-Hans-CN'));
    if (probeResponse?.ok) {
      probeReport = await probeResponse.json();
      probeIndex = new Map((probeReport.probes || []).map((item) => [item.id, item]));
    }
    if (upstreamResponse?.ok) {
      upstreamReport = await upstreamResponse.json();
      renderUpstream(upstreamReport);
    }
    if (verificationResponse?.ok) {
      verificationReport = await verificationResponse.json();
      renderVerification(verificationReport);
    }
    if (candidateResponse?.ok) {
      const candidate = await candidateResponse.json();
      if (candidate.verification_status === 'unverified-candidate') {
        candidateCount = Number(candidate.unique_candidate_apis) || 0;
      }
    }
    applyLanguage();
  } catch (error) {
    console.error('Unable to load catalog:', error);
    const state = document.getElementById('no-results');
    state.textContent = t().loadError;
    state.hidden = false;
    document.getElementById('empty-state').hidden = true;
  }
}

async function copyText(value) {
  try {
    await navigator.clipboard.writeText(value);
    return true;
  } catch {
    const field = document.createElement('textarea');
    field.value = value;
    field.setAttribute('readonly', '');
    field.style.position = 'fixed';
    field.style.opacity = '0';
    document.body.append(field);
    field.select();
    const ok = document.execCommand('copy');
    field.remove();
    return ok;
  }
}

document.body.addEventListener('click', async (event) => {
  const button = event.target.closest('[data-copy-url]');
  if (!button || button.dataset.busy === '1' || !button.dataset.copyUrl) return;
  const original = button.textContent;
  button.dataset.busy = '1';
  const ok = await copyText(button.dataset.copyUrl);
  button.textContent = ok ? t().copied : t().copyFailed;
  window.setTimeout(() => {
    if (button.isConnected) button.textContent = original;
    delete button.dataset.busy;
  }, 1600);
});

document.getElementById('tabs').addEventListener('click', (event) => {
  const tab = event.target.closest('.tab');
  if (!tab) return;
  activeCategory = tab.dataset.category;
  visibleLimit = PAGE_SIZE;
  render();
});

document.getElementById('search').addEventListener('input', () => {
  visibleLimit = PAGE_SIZE;
  render();
});

document.getElementById('load-more').addEventListener('click', () => {
  const rest = Number(document.getElementById('load-more').dataset.rest || 0);
  visibleLimit += Math.max(rest, PAGE_SIZE);
  render();
});
document.getElementById('theme-toggle').addEventListener('click', () => {
  const next = currentTheme() === 'dark' ? 'light' : 'dark';
  localStorage.setItem(THEME_KEY, next);
  applyTheme(next);
});
// No saved preference means the page follows the OS; track later OS switches too.
if (window.matchMedia) {
  window.matchMedia('(prefers-color-scheme: light)').addEventListener('change', (event) => {
    if (localStorage.getItem(THEME_KEY)) return;
    applyTheme(event.matches ? 'light' : 'dark');
  });
}
document.getElementById('language-toggle').addEventListener('click', () => {
  lang = lang === 'zh' ? 'en' : 'zh';
  localStorage.setItem('tvapi-language', lang);
  applyLanguage();
});
document.addEventListener('keydown', (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault();
    document.getElementById('search').focus();
  }
});

function initReveal() {
  const blocks = document.querySelectorAll('.block');
  if (!('IntersectionObserver' in window)
    || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  document.body.classList.add('reveal-ready');
  const observer = new IntersectionObserver((items) => {
    items.forEach((item) => {
      if (!item.isIntersecting) return;
      item.target.classList.add('is-in');
      observer.unobserve(item.target);
    });
  }, { rootMargin: '0px 0px -8% 0px' });
  blocks.forEach((block) => observer.observe(block));
}

// 背景星座粒子：纯装饰，标签页隐藏时停帧，减少动态效果时只画一帧。
function initFx() {
  const canvas = document.getElementById('fx');
  if (!canvas || !canvas.getContext) return;
  const ctx = canvas.getContext('2d');
  let width = 0;
  let height = 0;
  let points = [];
  let frame = 0;

  const resize = () => {
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    width = window.innerWidth;
    height = window.innerHeight;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    const count = Math.min(70, Math.round((width * height) / 22000));
    points = Array.from({ length: count }, () => ({
      x: Math.random() * width,
      y: Math.random() * height,
      vx: (Math.random() - 0.5) * 0.22,
      vy: (Math.random() - 0.5) * 0.22,
      r: Math.random() * 1.2 + 0.4,
    }));
  };

  const draw = () => {
    ctx.clearRect(0, 0, width, height);
    const light = document.documentElement.dataset.theme === 'light';
    const rgb = light ? '12,60,140' : '140,180,255';
    for (const p of points) {
      p.x += p.vx;
      p.y += p.vy;
      if (p.x < 0) p.x = width; else if (p.x > width) p.x = 0;
      if (p.y < 0) p.y = height; else if (p.y > height) p.y = 0;
      ctx.fillStyle = `rgba(${rgb},${light ? 0.26 : 0.4})`;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fill();
    }
    const reach = 130 * 130;
    for (let i = 0; i < points.length; i++) {
      for (let j = i + 1; j < points.length; j++) {
        const dx = points[i].x - points[j].x;
        const dy = points[i].y - points[j].y;
        const d2 = dx * dx + dy * dy;
        if (d2 > reach) continue;
        ctx.strokeStyle = `rgba(${rgb},${(1 - d2 / reach) * (light ? 0.13 : 0.2)})`;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(points[i].x, points[i].y);
        ctx.lineTo(points[j].x, points[j].y);
        ctx.stroke();
      }
    }
  };

  resize();
  window.addEventListener('resize', resize);
  if (reduceMotion()) {
    draw();
    return;
  }
  const tick = () => {
    draw();
    frame = requestAnimationFrame(tick);
  };
  frame = requestAnimationFrame(tick);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      cancelAnimationFrame(frame);
      frame = 0;
    } else if (!frame) {
      frame = requestAnimationFrame(tick);
    }
  });
}

function initProgress() {
  const bar = document.getElementById('progress-bar');
  if (!bar) return;
  const update = () => {
    const max = document.documentElement.scrollHeight - window.innerHeight;
    const k = max > 0 ? Math.min(1, window.scrollY / max) : 0;
    bar.style.transform = `scaleX(${k})`;
  };
  update();
  window.addEventListener('scroll', update, { passive: true });
  window.addEventListener('resize', update);
}

document.body.insertAdjacentHTML('afterbegin', STAR_DEFS);
applyLanguage();
initReveal();
initFx();
initProgress();
loadData();
