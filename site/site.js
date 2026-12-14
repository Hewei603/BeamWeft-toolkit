'use strict';

const byId = id => document.getElementById(id);
const english = {
  setup: 'Deployment', output: 'Full-chain sample', outputTitle: 'Real Full-Chain Simulation: 1064 → 1176.8 nm KGW Stimulated Raman Laser',
  license: 'Purchase & license', title: 'DETERMINISTIC LASER PHYSICS FOR YOUR AI AGENT.',
  lead: 'Drop specs, datasheets, spreadsheets and beam images into a folder. Your Agent orchestrates 64 deterministic solvers — across hot cavities, active/passive Q-switching, SHG/THG/OPO/Raman, ultrafast CPA, TMM coatings and 2D Fresnel diffraction — exporting dark/light report-ready schematics, 2D spot heatmaps and editable .beamweft projects.',
  choose: 'Connect my Agent', seeOutput: 'Inspect 1064→1176.8 nm Raman chain', loading: 'Loading release details…', retry: 'Try again',
  statSolvers: 'Deterministic physics solvers', statTools: 'Symmetric MCP / CLI tools', statPrecision: 'Double-precision analytic accuracy', statOffline: 'Local offline solver & licensing',
  hudPump: 'Active Q-Switch Cavity · 16.0 W avg', hudRaman: '18 mm Nm-cut · 2f–2f Mode-Match f=42 mm', hudStokes: '1st-Order Stokes · 98.1 µJ (0.1 W seed)', hudSpot: 'Detector w = 620.7 µm · Peak 29.2 kW',
  copyAgent: 'Copy prompt for Agent', copyCommand: 'Copy command', firstRun: 'Run a real mission right after setup',
  prompt: 'Run a full-chain 1064 nm active Q-switched hot cavity → KGW (901 cm⁻¹) stimulated Raman 1176.8 nm Stokes system with BeamWeft. Inspect axial beam radii and 2D Stokes receiver spot, and export chain_overview.png plus an editable .beamweft project.',
  copyPrompt: 'Copy sample request', licenseTitle: 'Purchase, trial & license', edition: 'BeamWeft Agent Toolkit',
  includes: '64 deterministic laser & optical solvers, 13 MCP/CLI tools, built-in dark/light SVG/PNG visualizer, zero-prescription Skill and .beamweft project export.',
  system: 'Platform', runtime: 'Execution', local: '100% local & offline', solversLabel: 'Engine', solversVal: '64 solvers · 13 tools · Full-chain', price: 'Price',
  wechatCaption: 'Scan WeCom QR or email for purchase & free trial', wecomOrg: 'Tundrak · BeamWeft', wecomScan: 'Scan with WeChat / WeCom', copyEmail: 'Copy official email',
  wechatTip: 'Scan WeCom QR or email contact@beamweft.com with your BW1-... device code for a free trial or offline .beamlicense. Bundle unlocks both Desktop & Toolkit.',
  download: 'Download installer (.pyz)', checkout: 'Purchase toolkit', share: 'Copy product page link',
  demoBody: 'Solved end-to-end by beamweft_chain: Stage 01 1064 nm active Q-switched hot cavity (16 W avg) → Stage 02 extracavity mode-matching & 18 mm KGW 901 cm⁻¹ stimulated Raman conversion (with phonon heat) → Stage 03 1176.82 nm Stokes collimation & 2D receiver irradiance map.',
  scope: 'Generated at 200 DPI by built-in visualizer.py · Zero manual stitching · Editable .beamweft exported', viewFull: 'Open full-res ↗', model: 'Download Raman chain JSON', plot: 'Download full-chain SVG', baseJson: 'Single-stage baseline',
  top: 'Back to top ↑', manualTitle: 'Copy text', manualText: 'Clipboard access was unavailable. Select and copy the text below.', close: 'Close',
};
const labels = [...document.querySelectorAll('[data-t]')].map(node => [node, node.textContent]);
const url = new URL(window.location.href);
let language = url.searchParams.get('lang') === 'en' ? 'en' : 'zh';
let release;
let selected;
let statusTimer;
let failed = false;

const say = (zh, en) => language === 'en' ? en : zh;
const nameOf = host => host.id === 'generic' ? say('其他 Agent', 'Other agent') : host.name;

const hostInstructions = {
  antigravity: {
    auto: ['安装器会自动合并 ~/.gemini/config/mcp_config.json 并把 Skill 安装到 ~/.agents/skills/beamweft/。安装完成后新开对话即可调用全部 13 项工具。',
      'The installer merges ~/.gemini/config/mcp_config.json and installs the Skill into ~/.agents/skills/beamweft/. Start a new conversation to use all 13 tools.'],
  },
  workbuddy: {
    auto: ['安装器会将 BeamWeft 加入当前用户的 WorkBuddy 配置。请在 WorkBuddy 的连接器中查看启用状态。',
      'The installer registers BeamWeft in your WorkBuddy configuration. Check its status in Connectors.'],
    manual: ['打开 WorkBuddy 的自定义连接器，在 MCP 设置中添加安装器生成的 BeamWeft 条目。',
      'Add the generated BeamWeft entry in your custom WorkBuddy MCP connectors.'],
  },
  trae: {manual: ['将安装器提供的 mcp.json 中的 BeamWeft 条目加入 TRAE 的 MCP 设置，并为正在使用的 Agent 启用它。',
    'Add the BeamWeft entry from the generated mcp.json to TRAE’s MCP settings and enable it for your agent.']},
  deepseek: {manual: ['把安装器生成的 deepseek-mcp.yaml 中的条目加入所用 Harness 配置，然后重新加载。',
    'Add the entry from the generated deepseek-mcp.yaml to your active Harness profile, then reload it.']},
};

function updateUrl(key, value) {
  const next = new URL(window.location.href);
  next.searchParams.set(key, value);
  history.replaceState(null, '', next);
}

function safeLink(value) {
  if (!value) return '';
  try {
    const resolved = new URL(value, document.baseURI);
    return ['https:', 'http:'].includes(resolved.protocol) ? resolved.href : '';
  } catch {
    return '';
  }
}

function shareableProductUrl() {
  if (release?.delivery !== 'public') return '';
  const canonical = safeLink(release.public_url);
  if (canonical) return canonical;
  return location.protocol === 'https:' ? location.origin + location.pathname : '';
}

function loadingState() {
  byId('load-status').textContent = failed
    ? say('未能读取本页的发行信息，请重新加载。', 'Release information could not be loaded. Please try again.')
    : say('正在读取发行信息…', 'Loading release details…');
  byId('load-status').hidden = Boolean(release);
  byId('retry').hidden = !failed;
}

function setLanguage() {
  document.documentElement.lang = language === 'en' ? 'en' : 'zh-CN';
  labels.forEach(([node, zh]) => { node.textContent = language === 'en' ? english[node.dataset.t] : zh; });
  byId('language').textContent = say('EN', '中文');
  byId('language').lang = say('en', 'zh-CN');
  byId('language').setAttribute('aria-label', say('Switch to English', '切换为中文'));
  byId('plot').alt = say('1064 到 1176.82 nm KGW 受激拉曼全链路光路总图、多波长光束半径曲线与二维光斑热图', '1064 to 1176.82 nm KGW stimulated Raman full-chain optical schematic, multi-wavelength beam radius profile and 2D Stokes spot heatmap');
  document.title = say('光学仿真 Agent 工具包 · BeamWeft', 'Agent Toolkit for optics · BeamWeft');
  loadingState();
  if (release) render();
}

function showTab(host, focus = false) {
  selected = host;
  for (const button of byId('host-tabs').children) {
    const active = button.dataset.host === host.id;
    button.tabIndex = active ? 0 : -1;
    button.setAttribute('aria-selected', String(active));
    if (active && focus) button.focus();
  }
  byId('host-panel').setAttribute('aria-labelledby', 'tab-' + host.id);
  byId('host-name').textContent = nameOf(host);
  const manual = host.mode === 'manual';
  byId('mode').textContent = manual ? say('安装后手动连接', 'Manual MCP connection') : say('自动注册 MCP', 'Automatic MCP registration');
  const specific = hostInstructions[host.id]?.[host.mode];
  let note = specific ? say(...specific) : manual
    ? say('安装后，在支持本地 stdio 的宿主中添加 mcp.json 里的 BeamWeft 条目。', 'Add the generated BeamWeft mcp.json entry to a host that supports local stdio.')
    : say('需要本机已安装该 Agent 的 CLI。安装器将工具注册到当前用户，随后在新会话中调用。', 'Requires this agent’s CLI on your computer. The installer registers the tools for your user. Open a new session after setup.');
  if (release.delivery === 'public' && !release.download_url && host.command) {
    note = say('取得安装包后，在它所在的文件夹执行以下命令。', 'Run the command in the folder containing your installer. ') + note;
  }
  byId('host-instructions').textContent = note;
  byId('command').textContent = host.command || '';
  byId('command').closest('.terminal').hidden = !host.command;
  byId('agent-copy').hidden = !host.command;
  byId('requirements').textContent = release.delivery === 'public'
    ? say('Windows PowerShell 和 Python 3.11 或更高版本。首次安装需要联网获取依赖。', 'Windows PowerShell and Python 3.11+. The initial installation downloads dependencies.')
    : say('Windows PowerShell；已有 Python 3.11+，或可用 winget 安装。首次需联网获取依赖。', 'Windows PowerShell with Python 3.11+ or winget. The initial installation downloads dependencies.');
}

function setTarget(host, focus = false) {
  updateUrl('host', host.id);
  showTab(host, focus);
}

function makeTab(host, index) {
  const tab = document.createElement('button');
  tab.type = 'button';
  tab.id = 'tab-' + host.id;
  tab.dataset.host = host.id;
  tab.setAttribute('role', 'tab');
  tab.setAttribute('aria-controls', 'host-panel');
  tab.textContent = nameOf(host);
  tab.onclick = () => setTarget(host);
  tab.onkeydown = event => {
    const count = release.hosts.length;
    const positions = {ArrowLeft: (index + count - 1) % count, ArrowRight: (index + 1) % count, Home: 0, End: count - 1};
    if (!(event.key in positions)) return;
    event.preventDefault();
    setTarget(release.hosts[positions[event.key]], true);
  };
  return tab;
}

function setLink(id, href) {
  const link = byId(id);
  link.hidden = !href;
  if (href) link.href = href;
  else link.removeAttribute('href');
}

function showAccess() {
  const publicPage = release.delivery === 'public';
  const checkout = publicPage ? safeLink(release.purchase_url) : '';
  const download = safeLink(release.download_url);
  byId('access').hidden = false;
  byId('price-row').hidden = release.delivery === 'installer' || !release.price_label;
  byId('price').textContent = release.price_label || say('企业微信扫码 / 邮件咨询报价', 'Scan WeCom QR or email for pricing');
  setLink('checkout', checkout);
  setLink('download', download);
  byId('wechat-direct').hidden = Boolean(checkout);
  byId('share').hidden = !shareableProductUrl();
  const purchase = checkout
    ? say('在购买页查看价格和授权条款。', 'See the purchase page for pricing and terms. ')
    : say('支持企业微信扫码或官方邮箱联系采购与免费试用。', 'Direct purchase & short-term trial available via WeCom QR or email. ');
  const install = download || checkout
    ? say('安装后运行 --license-status 查看设备码，导入 .beamlicense 文件即可离线计算。',
      'Run --license-status after setup to get your device code, then import your .beamlicense offline.')
    : '';
  byId('access-note').textContent = purchase + install;
}

function render() {
  byId('installer').hidden = false;
  byId('host-tabs').replaceChildren(...release.hosts.map(makeTab));
  showTab(selected || release.hosts.find(host => host.id === url.searchParams.get('host')) || release.hosts[0]);
  showAccess();
}

async function loadRelease() {
  failed = false;
  loadingState();
  try {
    const response = await fetch('./manifest.json', {cache: 'no-cache'});
    if (!response.ok) throw new Error('Unavailable manifest');
    const data = await response.json();
    if (!['preview','public','installer'].includes(data.delivery) || !Array.isArray(data.hosts) || !data.hosts.length ||
        data.hosts.some(h => !h || typeof h.id !== 'string' || typeof h.name !== 'string' || !['auto','manual'].includes(h.mode))) {
      throw new Error('Invalid release manifest');
    }
    release = data;
    render();
  } catch {
    failed = true;
  }
  loadingState();
}

async function copy(text) {
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    clearTimeout(statusTimer);
    byId('copy-status').textContent = say('已复制', 'Copied');
    statusTimer = setTimeout(() => { byId('copy-status').textContent = ''; }, 2000);
  } catch {
    const dialog = byId('manual-copy');
    const input = dialog.querySelector('textarea');
    input.value = text;
    if (typeof dialog.showModal === 'function') dialog.showModal();
    else dialog.setAttribute('open', '');
    input.focus();
    input.select();
  }
}

byId('retry').onclick = loadRelease;
byId('manual-copy').querySelector('form').onsubmit = event => {
  if (typeof byId('manual-copy').close !== 'function') {
    event.preventDefault();
    byId('manual-copy').removeAttribute('open');
  }
};
byId('command-copy').onclick = () => copy(selected?.command);
byId('prompt-copy').onclick = () => copy(byId('prompt').textContent);
byId('agent-copy').onclick = () => {
  if (!selected?.command) return;
  const name = nameOf(selected);
  const start = say('请为 ' + name + ' 安装 BeamWeft 光学仿真工具包。', 'Install the BeamWeft Agent Toolkit for ' + name + '. ');
  const location = release.delivery === 'public' && !release.download_url
    ? say('请从我已取得的安装包目录执行此命令。', 'Run the command in the folder containing my installer. ') : '';
  const finish = say('如需我在宿主里启用连接，请给出步骤。接通后检查授权。已激活时请运行随包示例，给我光束半径、曲线和可复算工程。需要激活时请告诉我设备码及如何导入授权文件。',
    'If this host requires manual setup, give me the steps. Check the license after connecting. If active, run the example and return its beam radius, plot and project. If activation is needed, give me the device code and import instructions.');
  copy(start + location + finish + '\n\n' + selected.command);
};
byId('share').onclick = () => copy(shareableProductUrl());
byId('email-copy').onclick = () => copy('contact@beamweft.com');
byId('language').onclick = () => {
  language = language === 'zh' ? 'en' : 'zh';
  updateUrl('lang', language);
  setLanguage();
};
setLanguage();
loadRelease();
