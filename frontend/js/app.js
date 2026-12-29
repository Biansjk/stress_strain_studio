/* ==========================================================================
 * Stress–Strain Studio — front-end controller
 * ========================================================================== */
(function () {
  'use strict';

  const $ = function (sel, root) { return (root || document).querySelector(sel); };
  const $$ = function (sel, root) { return Array.from((root || document).querySelectorAll(sel)); };
  const SS = window.SSCharts;

  const STATUS_LABEL = { ok: '正常', warn: '警告', error: '失败' };
  const DS_LABEL = { raw: '本地目录', uploads: '上传数据' };
  const MODE_LABEL = { auto: '自动仿射对齐', end: '终点锚定', onset: '起点锚定', load: '载荷起点对齐', manual: '手动偏移' };
  const ALIGN_HINTS = {
    auto: '自动模式：起载点 → 应力 0 s（应力记录起点，含预加载），失稳点 → 应力终点，线性映射。如预加载明显，建议改用“载荷起点对齐”或手动微调。',
    end: '终点锚定：只平移。失稳点对齐应力终点，加载前应变保持基线（起始段可能出现垂直段）。',
    onset: '起点锚定：只平移。起载点对齐应力 0 s，应力末端可能缺少对应应变。',
    load: '载荷起点对齐：应变起载点 → 检测到的载荷上升起点，失稳点 → 应力终点，再做线性伸缩；预加载段保留在应力曲线前端。',
    manual: '手动模式：不做自动锚定，仅按“附加时间偏移”平移应变时间，适合自行标定后的数据。'
  };
  const SMOOTHER_SHORT = { savgol: 'SG 平滑', butter: 'Butterworth', moving: '滑动平均', gaussian: '高斯平滑', whittaker: 'Whittaker', none: '未平滑' };
  const ALIGN_KEYS = ['align_mode', 'time_offset_s', 'strain_start_override_s', 'stress_start_override_s'];
  const STATS_METRICS = [
    { key: 'E_GPa', label: '弹性模量 E', unit: 'GPa', digits: 1 },
    { key: 'Rp02_MPa', label: 'Rp0.2', unit: 'MPa', digits: 1 },
    { key: 'peak_stress_MPa', label: '峰值应力', unit: 'MPa', digits: 1 },
    { key: 'peak_strain_pct', label: '峰值应变', unit: '%', digits: 2 },
    { key: 'end_strain_pct', label: '终止应变', unit: '%', digits: 2 },
    { key: 'true_peak_stress_MPa', label: '峰值真应力', unit: 'MPa', digits: 1 }
  ];
  const TABLE_METRICS = [
    { key: 'E_GPa', label: '弹性模量 E', unit: 'GPa', digits: 1 },
    { key: 'Rp02_MPa', label: '规定塑性压缩强度 Rp0.2', unit: 'MPa', digits: 1 },
    { key: 'peak_stress_MPa', label: '峰值应力 σmax', unit: 'MPa', digits: 1 },
    { key: 'peak_strain_pct', label: '峰值应变', unit: '%', digits: 2 },
    { key: 'end_stress_MPa', label: '终止应力', unit: 'MPa', digits: 1 },
    { key: 'end_strain_pct', label: '终止应变', unit: '%', digits: 2 },
    { key: 'true_peak_stress_MPa', label: '峰值真应力', unit: 'MPa', digits: 1 },
    { key: 'true_peak_strain_pct', label: '峰值真应变', unit: '%', digits: 2 }
  ];

  const state = {
    config: null,
    source: 'raw',
    dataset: null,
    result: null,
    params: {},
    activeId: null,
    selectedIds: new Set(),
    selectionInitialized: false,
    view: 'single',
    singleOpts: { showRaw: false, showGauges: true, showMarkers: true, showElastic: false, trueCurve: false },
    singleStrainOpts: { showRaw: true, showGauges: true, showResidual: false },
    axisBySample: {},
    fitSelect: { active: false, pending: null, dragging: false, startPx: null, pointerId: null },
    compareOpts: { showMarkers: true, trueCurve: false },
    statsMetric: 'E_GPa',
    charts: {},
    applyingParams: false,
    alignFormSampleId: null,
    analyzeTimer: null,
    analyzeSeq: 0,
    lastElapsed: null,
    loadingTimer: null,
    loadingShown: false,
    pendingAnalysis: false
  };

  /* ------------------------------------------------------------------ utils */
  function esc(v) {
    return String(v === null || v === undefined ? '' : v)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function fmt(v, d) { return SS.fmt(v, d); }
  function numOrNull(v) { return SS.num(v); }
  function kv(k, v) { return '<div class="kv"><span class="k">' + esc(k) + '</span><span class="v">' + v + '</span></div>'; }
  function fmtSize(n) {
    if (n === null || n === undefined) return '';
    if (n < 1024) return n + ' B';
    if (n < 1048576) return (n / 1024).toFixed(1) + ' KB';
    return (n / 1048576).toFixed(2) + ' MB';
  }

  function toast(message, type, ms) {
    const box = $('#toastContainer');
    const div = document.createElement('div');
    div.className = 'toast ' + (type || '');
    const icon = type === 'success' ? '✓' : type === 'error' ? '!' : type === 'warn' ? '!' : 'i';
    div.innerHTML = '<span class="t-icon">' + icon + '</span><span>' + esc(message) + '</span>';
    box.appendChild(div);
    setTimeout(function () {
      div.classList.add('out');
      setTimeout(function () { div.remove(); }, 260);
    }, ms || (type === 'error' ? 6500 : 3600));
  }

  function setStatus(text, kind) {
    $('#topStatusText').textContent = text;
    const dot = $('#topStatusDot');
    dot.className = 'status-dot' + (kind ? ' ' + kind : '');
  }
  function setBusy(on) {
    if (on) {
      if (state.loadingTimer) return;
      state.loadingTimer = setTimeout(function () {
        state.loadingTimer = null;
        state.loadingShown = true;
        $('#loadingOverlay').classList.remove('hidden');
      }, 160);
    } else {
      if (state.loadingTimer) { clearTimeout(state.loadingTimer); state.loadingTimer = null; }
      if (state.loadingShown) { state.loadingShown = false; $('#loadingOverlay').classList.add('hidden'); }
    }
  }

  async function api(path, options) {
    const opts = Object.assign({}, options || {});
    if (opts.body && !(opts.body instanceof FormData) && typeof opts.body !== 'string') {
      opts.body = JSON.stringify(opts.body);
      opts.headers = Object.assign({ 'Content-Type': 'application/json' }, opts.headers || {});
    }
    let res;
    try {
      res = await fetch(path, opts);
    } catch (e) {
      throw new Error('无法连接到本地服务，请确认后端仍在运行');
    }
    let data = null;
    const text = await res.text();
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
    if (!res.ok) {
      let detail = data && data.detail;
      if (detail && typeof detail !== 'string') detail = JSON.stringify(detail);
      throw new Error(detail || ('请求失败（HTTP ' + res.status + '）'));
    }
    return data;
  }

  /* ------------------------------------------------------------- form sync */
  function buildSelects() {
    const cfg = state.config;
    const align = $('#alignMode');
    align.innerHTML = (cfg.align_modes || []).map(function (m) { return '<option value="' + esc(m.value) + '">' + esc(m.label) + '</option>'; }).join('');
    const smootherOpts = (cfg.smoothers || []).map(function (m) { return '<option value="' + esc(m.value) + '">' + esc(m.label) + '</option>'; }).join('');
    $('#strainSmoother').innerHTML = smootherOpts;
    $('#stressSmoother').innerHTML = smootherOpts;
  }

  function optionalAlignNumber(v) {
    if (v === null || v === undefined || v === '') return null;
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }
  function activeAlignValues() {
    const vals = {
      align_mode: state.params.align_mode || 'auto',
      time_offset_s: Number.isFinite(Number(state.params.time_offset_s)) ? Number(state.params.time_offset_s) : 0,
      strain_start_override_s: optionalAlignNumber(state.params.strain_start_override_s),
      stress_start_override_s: optionalAlignNumber(state.params.stress_start_override_s)
    };
    const ovs = state.params && state.params.align_overrides;
    if (state.activeId && ovs && typeof ovs === 'object' && Object.prototype.hasOwnProperty.call(ovs, state.activeId)) {
      const src = ovs[state.activeId] || {};
      ALIGN_KEYS.forEach(function (k) {
        if (!Object.prototype.hasOwnProperty.call(src, k)) return;
        if (k === 'align_mode') vals[k] = String(src[k]);
        else if (k === 'time_offset_s') {
          const n = Number(src[k]);
          if (Number.isFinite(n)) vals[k] = n;
        } else vals[k] = optionalAlignNumber(src[k]);
      });
    }
    return vals;
  }
  function alignValuesEqual(a, b) {
    if (!a || !b) return false;
    if (String(a.align_mode) !== String(b.align_mode)) return false;
    if (Math.abs(Number(a.time_offset_s) - Number(b.time_offset_s)) > 1e-9) return false;
    for (let i = 0; i < 2; i++) {
      const key = i === 0 ? 'strain_start_override_s' : 'stress_start_override_s';
      const x = a[key], y = b[key];
      const xNone = (x === null || x === undefined), yNone = (y === null || y === undefined);
      if (xNone && yNone) continue;
      if (xNone || yNone || Math.abs(Number(x) - Number(y)) > 1e-9) return false;
    }
    return true;
  }
  function readAlignFormValues() {
    const eff = activeAlignValues();
    const modeEl = $('#paramForm [data-param="align_mode"]');
    const offEl = $('#paramForm [data-param="time_offset_s"]');
    const modeVal = modeEl ? String(modeEl.value || '') : '';
    let offset = eff.time_offset_s;
    if (offEl) {
      const raw = String(offEl.value || '').trim();
      if (raw === '') offset = 0;
      else {
        const n = Number(raw);
        if (Number.isFinite(n)) offset = n;
      }
    }
    const out = {
      align_mode: modeVal || eff.align_mode,
      time_offset_s: offset,
      strain_start_override_s: eff.strain_start_override_s,
      stress_start_override_s: eff.stress_start_override_s
    };
    ['strain_start_override_s', 'stress_start_override_s'].forEach(function (key) {
      const el = $('#paramForm [data-param="' + key + '"]');
      if (!el) return;
      const raw = String(el.value || '').trim();
      out[key] = raw === '' ? null : optionalAlignNumber(raw);
    });
    return out;
  }
  function syncAlignFormFromState() {
    const vals = activeAlignValues();
    ALIGN_KEYS.forEach(function (k) {
      const el = $('#paramForm [data-param="' + k + '"]');
      if (!el) return;
      if (el.type === 'checkbox') el.checked = !!vals[k];
      else el.value = (vals[k] === null || vals[k] === undefined) ? '' : vals[k];
    });
    state.alignFormSampleId = state.activeId || null;
    if (typeof updateAlignHint === 'function') updateAlignHint();
  }
  function syncAlignFormIfSampleChanged() {
    if ((state.activeId || null) !== (state.alignFormSampleId || null)) syncAlignFormFromState();
  }
  function migrateLegacyAlignOverrides() {
    if (!state.config || !state.params || !state.dataset) return false;
    const defaults = state.config.default_params || {};
    const existing = state.params.align_overrides;
    if (existing && typeof existing === 'object' && Object.keys(existing).length) return false;
    const legacy = {};
    let differs = false;
    ALIGN_KEYS.forEach(function (k) {
      const def = defaults[k];
      const cur = state.params[k];
      const curNone = (cur === null || cur === undefined), defNone = (def === null || def === undefined);
      const same = curNone ? defNone : (!defNone && String(cur) === String(def));
      if (!same) differs = true;
      legacy[k] = curNone ? def : cur;
    });
    if (!differs) return false;
    const ids = (state.dataset.strain_files || []).filter(function (x) { return x && x.has_stress; }).map(function (x) { return x.sample_id; });
    if (!ids.length) return false;
    const nextOverrides = {};
    ids.forEach(function (id) {
      const item = {};
      ALIGN_KEYS.forEach(function (k) { item[k] = legacy[k]; });
      nextOverrides[id] = item;
    });
    const nextParams = Object.assign({}, state.params, { align_overrides: nextOverrides });
    ALIGN_KEYS.forEach(function (k) { nextParams[k] = defaults[k]; });
    state.params = nextParams;
    saveParamSettings();
    return true;
  }

  function clearActiveAlignOverride() {
    if (!state.activeId) return;
    const overrides = state.params.align_overrides || {};
    if (!Object.prototype.hasOwnProperty.call(overrides, state.activeId)) {
      toast('当前样品没有独立对齐设置', 'info');
      return;
    }
    const next = Object.assign({}, overrides);
    delete next[state.activeId];
    state.params = Object.assign({}, state.params, { align_overrides: next });
    saveParamSettings();
    syncAlignFormFromState();
    updateAlignHint();
    setStatus('已清除当前样品对齐设置，正在重新计算…', 'busy');
    scheduleAnalysis(80);
  }

  function syncFormFromParams() {
    state.applyingParams = true;
    try {
      $$('#paramForm [data-param]').forEach(function (el) {
        const key = el.dataset.param;
        const val = state.params[key];
        if (el.type === 'checkbox') el.checked = !!val;
        else el.value = (val === null || val === undefined) ? '' : val;
      });
      updateParamVisibility();
      syncAlignFormFromState();
    } finally {
      state.applyingParams = false;
    }
  }

  function readControl(key) {
    const el = $('#paramForm [data-param="' + key + '"]');
    if (!el) return undefined;
    if (el.type === 'checkbox') return el.checked;
    return el.value;
  }

  function updateParamVisibility() {
    $$('#paramForm [data-show-when]').forEach(function (el) {
      const spec = el.dataset.showWhen.split(':');
      const key = spec[0], allowed = spec[1].split(',');
      const val = String(readControl(key));
      el.classList.toggle('hidden', allowed.indexOf(val) === -1);
    });
  }

  function updateAlignHint() {
    const mode = String(readControl('align_mode') || 'auto');
    $('#alignHint').textContent = ALIGN_HINTS[mode] || '';
  }

  function collectParams() {
    const out = Object.assign({}, state.params);
    $$('#paramForm [data-param]').forEach(function (el) {
      const key = el.dataset.param;
      // alignment fields are per-sample overrides (handled separately)
      if (ALIGN_KEYS.indexOf(key) !== -1) return;
      if (el.type === 'checkbox') out[key] = el.checked;
      else if (el.type === 'number') {
        const raw = String(el.value || '').trim();
        const defaultIsNull = !!(state.config && state.config.default_params && state.config.default_params[key] === null);
        if (raw === '' && defaultIsNull) {
          out[key] = null;
        } else {
          const v = parseFloat(raw);
          out[key] = Number.isFinite(v) ? v : state.params[key];
        }
      } else out[key] = el.value;
    });
    return out;
  }

  function onParamChanged() {
    if (state.applyingParams) return;
    let next = collectParams();
    const alignNext = readAlignFormValues();
    const alignCur = activeAlignValues();
    let changed = JSON.stringify(next) !== JSON.stringify(state.params);
    if (!alignValuesEqual(alignNext, alignCur)) {
      if (state.activeId) {
        const overrides = Object.assign({}, next.align_overrides || {});
        overrides[state.activeId] = {
          align_mode: alignNext.align_mode,
          time_offset_s: alignNext.time_offset_s,
          strain_start_override_s: alignNext.strain_start_override_s,
          stress_start_override_s: alignNext.stress_start_override_s
        };
        next = Object.assign({}, next, { align_overrides: overrides });
      } else {
        ALIGN_KEYS.forEach(function (k) { next[k] = alignNext[k]; });
      }
      changed = true;
    }
    updateParamVisibility();
    updateAlignHint();
    if (!changed) return;
    state.params = next;
    saveParamSettings();
    setStatus('参数已调整，正在重新计算…', 'busy');
    scheduleAnalysis();
  }

  function scheduleAnalysis(delay) {
    if (state.analyzeTimer) clearTimeout(state.analyzeTimer);
    state.analyzeTimer = setTimeout(function () {
      state.analyzeTimer = null;
      runAnalysis();
    }, delay === undefined ? 380 : delay);
  }

  /* -------------------------------------------------------------- analysis */
  function ensureSelection() {
    const results = state.result.results || [];
    const ids = results.map(function (r) { return r.id; });
    const okIds = results.filter(function (r) { return r.status !== 'error'; }).map(function (r) { return r.id; });
    let axisPruned = false;
    Object.keys(state.axisBySample).forEach(function (id) { if (ids.indexOf(id) === -1) { delete state.axisBySample[id]; axisPruned = true; } });
    if (axisPruned) saveAxisSettings();
    if (!state.selectionInitialized) {
      state.selectedIds = new Set(okIds.length ? okIds : ids);
      state.selectionInitialized = true;
    } else {
      state.selectedIds = new Set(Array.from(state.selectedIds).filter(function (id) { return ids.indexOf(id) !== -1; }));
      if (!state.selectedIds.size) state.selectedIds = new Set(okIds.length ? okIds : ids);
    }
    if (!state.activeId || ids.indexOf(state.activeId) === -1) {
      state.activeId = okIds[0] || ids[0] || null;
    }
  }

  async function runAnalysis() {
    if (!state.config) return;
    const seq = ++state.analyzeSeq;
    state.pendingAnalysis = true;
    setBusy(true);
    setStatus('正在对齐、滤波并提取指标…', 'busy');
    try {
      const res = await api('/api/analyze', {
        method: 'POST',
        body: { source: state.source, params: state.params }
      });
      if (seq !== state.analyzeSeq) return;
      state.result = res;
      state.params = Object.assign({}, res.params || state.params);
      saveParamSettings();
      state.lastElapsed = res.dataset ? res.dataset.elapsed_s : null;
      state.pendingAnalysis = false;
      ensureSelection();
      renderAll();
      const n = (res.results || []).length;
      setStatus('分析完成 · ' + n + ' 个样品 · ' + (state.lastElapsed != null ? Number(state.lastElapsed).toFixed(2) : '—') + ' s', 'ok');
      return true;
    } catch (e) {
      if (seq !== state.analyzeSeq) return;
      state.pendingAnalysis = false;
      setStatus('分析失败：' + e.message, 'error');
      toast(e.message, 'error', 7000);
      return false;
    } finally {
      if (seq === state.analyzeSeq) setBusy(false);
    }
  }

  async function loadDataset(source) {
    const listing = await api('/api/dataset?source=' + encodeURIComponent(source));
    state.source = source;
    state.dataset = listing;
    updateSourceSwitch();
    renderDatasetInfo();
    renderDimensionInputs();
    migrateLegacyAlignOverrides();
  }

  async function switchSource(source) {
    if (source === state.source) return;
    if (state.fitSelect.active || state.fitSelect.pending) fitCancel();
    try {
      const listing = await api('/api/dataset?source=' + encodeURIComponent(source));
      if (source === 'uploads' && (!(listing.stress_files || []).length || !(listing.strain_files || []).length)) {
        toast('上传数据为空：请先导入应力与应变文件', 'warn');
        openModal('uploadModal');
        refreshUploadCurrent();
        return;
      }
      state.dataset = listing;
      state.source = source;
      state.selectionInitialized = false;
      state.activeId = null;
      state.params = collectParams();
      updateSourceSwitch();
      renderDatasetInfo();
      renderDimensionInputs();
      migrateLegacyAlignOverrides();
      await runAnalysis();
    } catch (e) {
      toast(e.message, 'error', 6500);
    }
  }

  function updateSourceSwitch() {
    $$('#sourceSwitch button').forEach(function (b) { b.classList.toggle('active', b.dataset.source === state.source); });
  }

  /* --------------------------------------------------------------- helpers */
  function activeSample() {
    if (!state.result) return null;
    return (state.result.results || []).find(function (r) { return r.id === state.activeId; }) || null;
  }
  function selectedSamples() {
    if (!state.result) return [];
    return (state.result.results || []).filter(function (r) { return state.selectedIds.has(r.id) && r.status !== 'error' && r.curve; });
  }
  function groupColor(group) {
    if (state.result && state.result.dataset && state.result.dataset.groups) {
      const g = state.result.dataset.groups.find(function (x) { return x.name === group; });
      if (g && g.color) return g.color;
    }
    return SS.groupColor(group);
  }
  function smootherShort(params) {
    const method = params.strain_smoother || 'savgol';
    const base = SMOOTHER_SHORT[method] || method;
    let text = base;
    if (method === 'savgol' || method === 'moving' || method === 'gaussian') text = base + ' ' + params.strain_window_s + ' s';
    else if (method === 'butter') text = base + ' ' + params.strain_cutoff_hz + ' Hz';
    else if (method === 'whittaker') text = base + ' λ=' + params.strain_lambda;
    if (params.adaptive_enhance) text += ' + 自适应强化';
    return text;
  }
  function logHtml(lines) {
    if (!lines || !lines.length) return '<span style="color:#94a3b8">暂无日志</span>';
    return lines.map(function (line) {
      const cls = line.indexOf('[ERROR]') !== -1 ? 'lg-err' : (line.indexOf('[WARN]') !== -1 ? 'lg-warn' : '');
      return '<span class="' + cls + '">' + esc(line) + '</span>';
    }).join('\n');
  }

  /* ----------------------------------------------------------- axis ranges */
  const AXIS_KEYS = ['xMin', 'xMax', 'yMin', 'yMax', 'tMin', 'tMax', 'eMin', 'eMax'];
  const AXIS_PAIRS = [
    ['xMin', 'xMax', '主图 X 轴（应变）'],
    ['yMin', 'yMax', '主图 Y 轴（应力）'],
    ['tMin', 'tMax', '应变–时间图 X 轴（时间）'],
    ['eMin', 'eMax', '应变–时间图 Y 轴（应变）']
  ];
  function axisForActive() {
    if (!state.activeId) return null;
    return state.axisBySample[state.activeId] || null;
  }
  function allAxisNull(cfg) {
    return AXIS_KEYS.every(function (k) { return cfg[k] === null || cfg[k] === undefined; });
  }
  function updateAxisPanel() {
    const cfg = (state.activeId && state.axisBySample[state.activeId]) || {};
    AXIS_KEYS.forEach(function (k) {
      const el = $('#axis_' + k);
      if (el) el.value = (cfg[k] === null || cfg[k] === undefined) ? '' : String(cfg[k]);
    });
    const msg = $('#axisPanelMsg');
    if (msg) {
      const n = Object.keys(state.axisBySample).length;
      const custom = state.activeId && state.axisBySample[state.activeId] ? '自定义' : '自动';
      msg.textContent = '当前样品：' + (state.activeId || '—') + ' · 坐标范围：' + custom + '；已保存自定义范围的样品数：' + n;
    }
  }
  function readAxisInputs() {
    const cfg = {};
    for (let i = 0; i < AXIS_KEYS.length; i++) {
      const key = AXIS_KEYS[i];
      const el = $('#axis_' + key);
      const raw = el ? String(el.value || '').trim() : '';
      if (raw === '') { cfg[key] = null; continue; }
      const v = Number(raw);
      if (!Number.isFinite(v)) return { error: '“' + raw + '”不是有效的坐标数值' };
      cfg[key] = v;
    }
    for (let i = 0; i < AXIS_PAIRS.length; i++) {
      const pair = AXIS_PAIRS[i];
      if (cfg[pair[0]] !== null && cfg[pair[1]] !== null && cfg[pair[0]] >= cfg[pair[1]]) {
        return { error: pair[2] + '：最小值必须小于最大值' };
      }
    }
    return { cfg: cfg };
  }
  function refreshChartsForAxis() {
    if (!state.result) return;
    if (state.view === 'single') renderSingleChart();
    else if (state.view === 'compare') renderCompare();
  }
  function applyAxisInputs() {
    const r = readAxisInputs();
    if (r.error) { toast(r.error, 'warn'); updateAxisPanel(); return false; }
    if (!state.activeId) return false;
    if (allAxisNull(r.cfg)) delete state.axisBySample[state.activeId];
    else state.axisBySample[state.activeId] = r.cfg;
    saveAxisSettings();
    refreshChartsForAxis();
    updateAxisPanel();
    return true;
  }
  function applyAxisToAll() {
    const r = readAxisInputs();
    if (r.error) { toast(r.error, 'warn'); updateAxisPanel(); return; }
    const ids = (state.result ? state.result.results : []).filter(function (s) { return s.status !== 'error'; }).map(function (s) { return s.id; });
    if (!ids.length) return;
    if (allAxisNull(r.cfg)) {
      const existing = Object.keys(state.axisBySample).filter(function (id) { return ids.indexOf(id) !== -1; });
      if (existing.length && !window.confirm('当前输入框全部为空（自动范围）。确定要清除全部 ' + existing.length + ' 个样品的自定义坐标范围吗？')) return;
      ids.forEach(function (id) { delete state.axisBySample[id]; });
      toast('已清除全部样品的坐标范围，恢复自动', 'success');
    } else {
      ids.forEach(function (id) { state.axisBySample[id] = Object.assign({}, r.cfg); });
      toast('已将当前坐标范围应用到 ' + ids.length + ' 个样品', 'success');
    }
    saveAxisSettings();
    refreshChartsForAxis();
    updateAxisPanel();
  }
  function resetAxisForActive() {
    if (!state.activeId) return;
    delete state.axisBySample[state.activeId];
    saveAxisSettings();
    updateAxisPanel();
    refreshChartsForAxis();
    toast('当前样品已恢复自动坐标范围', 'info');
  }
  function toggleAxisPanel() {
    const panel = $('#axisPanel');
    if (!panel) return;
    const open = panel.classList.contains('hidden');
    panel.classList.toggle('hidden', !open);
    const btn = $('#btnAxisPanel');
    if (btn) btn.classList.toggle('active', open);
    if (open) updateAxisPanel();
  }
  function saveAxisSettings() {
    try {
      window.localStorage.setItem('sss_axis_v1', JSON.stringify(state.axisBySample));
    } catch (e) { /* storage may be unavailable: ignore */ }
  }
  function loadAxisSettings() {
    try {
      const raw = window.localStorage.getItem('sss_axis_v1');
      if (!raw) return;
      const obj = JSON.parse(raw);
      if (!obj || typeof obj !== 'object') return;
      const out = {};
      Object.keys(obj).forEach(function (id) {
        const src = obj[id];
        if (!src || typeof src !== 'object') return;
        const cfg = {};
        let any = false;
        AXIS_KEYS.forEach(function (k) {
          const v = src[k];
          if (typeof v === 'number' && Number.isFinite(v)) { cfg[k] = v; any = true; }
          else cfg[k] = null;
        });
        if (any) out[id] = cfg;
      });
      state.axisBySample = out;
    } catch (e) { /* corrupt storage: ignore */ }
  }

  /* ------------------------------------------ persisted params/view options */
  const PARAM_STORAGE_KEY = 'sss_params_v1';
  const VIEW_OPT_STORAGE_KEY = 'sss_view_opts_v1';
  function saveParamSettings() {
    if (!state.config) return;
    try {
      const defaults = state.config.default_params || {};
      const out = {};
      Object.keys(defaults).forEach(function (k) {
        if (Object.prototype.hasOwnProperty.call(state.params, k)) out[k] = state.params[k];
      });
      window.localStorage.setItem(PARAM_STORAGE_KEY, JSON.stringify({
        version: 1, savedAt: new Date().toISOString(), params: out
      }));
    } catch (e) { /* storage unavailable: ignore */ }
  }
  function loadParamSettings() {
    if (!state.config) return false;
    try {
      const raw = window.localStorage.getItem(PARAM_STORAGE_KEY);
      if (!raw) return false;
      const obj = JSON.parse(raw);
      const saved = (obj && typeof obj === 'object' && obj.params && typeof obj.params === 'object') ? obj.params : null;
      if (!saved) return false;
      const defaults = state.config.default_params || {};
      const next = Object.assign({}, defaults);
      Object.keys(defaults).forEach(function (k) {
        if (!Object.prototype.hasOwnProperty.call(saved, k)) return;
        const d = defaults[k];
        let v = saved[k];
        if (d === null) {
          if (v !== null && typeof v === 'object') return;
        } else if (typeof d === 'boolean') {
          if (typeof v !== 'boolean') return;
        } else if (typeof d === 'number') {
          if (typeof v === 'boolean' || v === null || v === '') return;
          const n = Number(v);
          if (!Number.isFinite(n)) return;
          v = n;
        } else if (typeof d === 'string') {
          if (v === null || typeof v === 'object') return;
          v = String(v);
        } else if (d && typeof d === 'object' && !Array.isArray(d)) {
          if (!v || typeof v !== 'object' || Array.isArray(v)) return;
          const clean = {};
          if (k === 'modulus_overrides') {
            Object.keys(v).forEach(function (sid) {
              const ov = v[sid];
              if (!ov || typeof ov !== 'object') return;
              const lo = Number(ov.min_pct), hi = Number(ov.max_pct);
              if (Number.isFinite(lo) && Number.isFinite(hi) && lo >= 0 && hi > lo) {
                const item = { min_pct: lo, max_pct: hi };
                if (ov.min_stress_mpa != null || ov.max_stress_mpa != null) {
                  const sLo = Number(ov.min_stress_mpa), sHi = Number(ov.max_stress_mpa);
                  if (Number.isFinite(sLo) && Number.isFinite(sHi) && sHi > sLo) {
                    item.min_stress_mpa = sLo;
                    item.max_stress_mpa = sHi;
                  }
                }
                clean[String(sid)] = item;
              }
            });
          } else if (k === 'sample_dimensions') {
            Object.keys(v).forEach(function (sid) {
              const dim = v[sid];
              if (!dim || typeof dim !== 'object') return;
              const L = Number(dim.length_mm), W = Number(dim.width_mm);
              if (Number.isFinite(L) && Number.isFinite(W) && L > 0 && W > 0) {
                clean[String(sid)] = { length_mm: L, width_mm: W };
              }
            });
          } else if (k === 'align_overrides') {
            Object.keys(v).forEach(function (sid) {
              const ov = v[sid];
              if (!ov || typeof ov !== 'object') return;
              const item = {};
              if (typeof ov.align_mode === 'string' && ov.align_mode) item.align_mode = ov.align_mode;
              if (ov.time_offset_s != null && ov.time_offset_s !== '') {
                const n = Number(ov.time_offset_s);
                if (Number.isFinite(n)) item.time_offset_s = n;
              }
              ['strain_start_override_s', 'stress_start_override_s'].forEach(function (key) {
                if (!Object.prototype.hasOwnProperty.call(ov, key)) return;
                const val = ov[key];
                if (val == null || val === '') item[key] = null;
                else {
                  const n = Number(val);
                  if (Number.isFinite(n)) item[key] = n;
                }
              });
              if (Object.keys(item).length) clean[String(sid)] = item;
            });
          } else {
            return;
          }
          v = clean;
        } else {
          return;
        }
        next[k] = v;
      });
      state.params = next;
      return true;
    } catch (e) { return false; }
  }
  function saveViewOptions() {
    try {
      window.localStorage.setItem(VIEW_OPT_STORAGE_KEY, JSON.stringify({
        singleOpts: state.singleOpts,
        singleStrainOpts: state.singleStrainOpts,
        compareOpts: state.compareOpts
      }));
    } catch (e) { /* storage unavailable: ignore */ }
  }
  function loadViewOptions() {
    try {
      const raw = window.localStorage.getItem(VIEW_OPT_STORAGE_KEY);
      if (!raw) return;
      const obj = JSON.parse(raw);
      if (!obj || typeof obj !== 'object') return;
      [['singleOpts', state.singleOpts], ['singleStrainOpts', state.singleStrainOpts], ['compareOpts', state.compareOpts]].forEach(function (pair) {
        const target = pair[1];
        const src = obj[pair[0]];
        if (!src || typeof src !== 'object') return;
        Object.keys(target).forEach(function (k) {
          if (typeof src[k] === 'boolean') target[k] = src[k];
        });
      });
    } catch (e) { /* corrupt storage: ignore */ }
  }

  /* ------------------------------------------- sample dimensions (area) */
  function dimensionDefault(id) {
    const list = (state.dataset && state.dataset.strain_files) || [];
    for (let i = 0; i < list.length; i++) {
      const it = list[i];
      if (it.sample_id === id && it.dims && it.dims.thickness_mm != null && it.dims.width_mm != null) {
        return { length_mm: Number(it.dims.thickness_mm), width_mm: Number(it.dims.width_mm) };
      }
    }
    return null;
  }
  function dimensionOverride(id) {
    const dims = state.params && state.params.sample_dimensions;
    return (id && dims && typeof dims === 'object' && Object.prototype.hasOwnProperty.call(dims, id)) ? dims[id] : null;
  }
  function dimensionCandidateIds() {
    const list = (state.dataset && state.dataset.strain_files) || [];
    const ids = list.filter(function (x) { return x.has_stress; }).map(function (x) { return x.sample_id; });
    if (ids.length) return ids;
    return state.result ? ((state.result.results || []).map(function (r) { return r.id; })) : [];
  }
  function refreshDimensionRows() {
    $$('#dimensionList .dim-row').forEach(function (row) {
      const id = row.dataset.dimId;
      const lEl = row.querySelector('[data-dim-field="length_mm"]');
      const wEl = row.querySelector('[data-dim-field="width_mm"]');
      const lRaw = lEl ? String(lEl.value || '').trim() : '';
      const wRaw = wEl ? String(wEl.value || '').trim() : '';
      const l = Number(lRaw), w = Number(wRaw);
      const bothEmpty = lRaw === '' && wRaw === '';
      const valid = lRaw !== '' && wRaw !== '' && Number.isFinite(l) && Number.isFinite(w) && l > 0 && w > 0;
      const rowInvalid = !bothEmpty && !valid;
      const current = dimensionOverride(id);
      const isManual = valid && !!current && Math.abs(Number(current.length_mm) - l) < 1e-9 && Math.abs(Number(current.width_mm) - w) < 1e-9;
      row.classList.toggle('invalid', rowInvalid);
      row.classList.toggle('manual', isManual);
      const areaEl = row.querySelector('.dim-area');
      if (!areaEl) return;
      let area = null;
      if (valid) area = l * w;
      else if (bothEmpty) {
        const def = dimensionDefault(id);
        if (def) area = def.length_mm * def.width_mm;
      }
      areaEl.textContent = rowInvalid ? '待补全' : (area != null ? area.toFixed(2) : '—');
      areaEl.title = isManual ? '使用本样品手动尺寸' : '使用文件尺寸（或留空回退）';
    });
  }
  function renderDimensionInputs() {
    const box = $('#dimensionList');
    if (!box) return;
    const ids = dimensionCandidateIds();
    const count = $('#dimensionCount');
    if (count) count.textContent = String(ids.length);
    if (!ids.length) { box.innerHTML = '<div class="field-hint">暂无已配对样品</div>'; return; }
    box.innerHTML = ids.map(function (id) {
      const ov = dimensionOverride(id);
      const def = dimensionDefault(id) || {};
      const L = ov && ov.length_mm != null ? ov.length_mm : (def.length_mm != null ? def.length_mm : '');
      const W = ov && ov.width_mm != null ? ov.width_mm : (def.width_mm != null ? def.width_mm : '');
      return '<div class="dim-row" data-dim-id="' + esc(id) + '">' +
        '<span class="dim-id">' + esc(id) + '</span>' +
        '<input class="dim-input" type="number" step="0.01" min="0" inputmode="decimal" data-dim-field="length_mm" value="' + esc(L) + '" aria-label="' + esc(id) + ' 长 (mm)">' +
        '<input class="dim-input" type="number" step="0.01" min="0" inputmode="decimal" data-dim-field="width_mm" value="' + esc(W) + '" aria-label="' + esc(id) + ' 宽 (mm)">' +
        '<span class="dim-area">—</span>' +
        '</div>';
    }).join('');
    refreshDimensionRows();
  }
  function onDimensionChanged(e) {
    const input = e.target && e.target.closest ? e.target.closest('input[data-dim-field]') : null;
    if (!input) return;
    const row = input.closest('.dim-row');
    if (!row) return;
    const id = row.dataset.dimId;
    const prev = state.params.sample_dimensions || {};
    const next = Object.assign({}, prev);
    const lRaw = String(row.querySelector('[data-dim-field="length_mm"]').value || '').trim();
    const wRaw = String(row.querySelector('[data-dim-field="width_mm"]').value || '').trim();
    const l = Number(lRaw), w = Number(wRaw);
    let changed = false;
    if (lRaw === '' && wRaw === '') {
      // both cleared -> fall back to the dimensions embedded in the load file
      if (Object.prototype.hasOwnProperty.call(next, id)) { delete next[id]; changed = true; }
    } else if (lRaw !== '' && wRaw !== '' && Number.isFinite(l) && Number.isFinite(w) && l > 0 && w > 0) {
      const def = dimensionDefault(id);
      // Typing the same values as the file dimensions keeps the fallback
      // (no redundant manual override for every untouched row).
      if (def && Math.abs(def.length_mm - l) < 1e-9 && Math.abs(def.width_mm - w) < 1e-9) {
        if (Object.prototype.hasOwnProperty.call(next, id)) { delete next[id]; changed = true; }
      } else {
        const cur = next[id];
        if (!cur || Math.abs(Number(cur.length_mm) - l) > 1e-12 || Math.abs(Number(cur.width_mm) - w) > 1e-12) {
          next[id] = { length_mm: l, width_mm: w };
          changed = true;
        }
      }
    }
    if (changed) {
      state.params = Object.assign({}, state.params, { sample_dimensions: next });
      saveParamSettings();
      setStatus('样品尺寸已更新，正在重新计算应力与指标…', 'busy');
      scheduleAnalysis();
    }
    refreshDimensionRows();
  }

  /* ------------------------------------------------------------- renderers */
  function renderDatasetInfo() {
    const el = $('#datasetInfo');
    const ds = state.dataset;
    const resDs = state.result && state.result.dataset;
    if (!ds) { el.innerHTML = '<div class="field-hint">正在读取数据目录…</div>'; return; }
    const matched = resDs && state.source === 'raw' ? resDs.matched.length : (ds.matched || []).length;
    const stressN = (ds.stress_files || []).length;
    const strainN = (ds.strain_files || []).length;
    let html = '';
    html += '<div class="ds-row"><span>当前数据源</span><b>' + DS_LABEL[state.source] + '</b></div>';
    html += '<div class="ds-row"><span>应力 / 应变文件</span><b>' + stressN + ' / ' + strainN + '</b></div>';
    html += '<div class="ds-row"><span>已配对样品</span><b class="' + (matched ? 'ds-ok' : 'ds-warn') + '">' + matched + ' 个</b></div>';
    html += '<div class="ds-row"><span>最近分析耗时</span><b>' + (state.lastElapsed != null ? Number(state.lastElapsed).toFixed(2) + ' s' : '—') + '</b></div>';
    if (state.result && state.result.dataset && state.result.dataset.log) {
      const warns = state.result.dataset.log.filter(function (l) { return l.indexOf('[WARN]') !== -1 || l.indexOf('[ERROR]') !== -1; });
      if (warns.length) html += '<div class="ds-row"><span>数据源提示</span><b class="ds-warn" title="' + esc(warns.join('\n')) + '">' + warns.length + ' 条</b></div>';
    }
    html += '<div class="ds-path">' + esc(ds.root || '') + '</div>';
    if (state.source === 'uploads' && !matched) {
      html += '<div class="field-hint">尚未上传有效数据，点击右上角“导入数据”添加文件。</div>';
    }
    el.innerHTML = html;
  }

  function renderSampleList() {
    const el = $('#sampleList');
    if (!state.result) { el.innerHTML = '<div class="empty-state">正在加载样品…</div>'; return; }
    const results = state.result.results || [];
    const groups = (state.result.dataset && state.result.dataset.groups) || [];
    const order = groups.map(function (g) { return g.name; });
    results.forEach(function (r) { if (order.indexOf(r.group) === -1) order.push(r.group); });
    let html = '';
    let count = 0;
    order.forEach(function (gname) {
      const members = results.filter(function (r) { return r.group === gname; });
      if (!members.length) return;
      html += '<div class="sample-group"><div class="group-header"><span class="group-dot" style="background:' + groupColor(gname) + '"></span><span>' + esc(gname) + '</span><span class="group-count">' + members.length + ' 个</span></div>';
      members.forEach(function (r) {
        count++;
        const m = r.metrics || {};
        const active = r.id === state.activeId;
        const checked = state.selectedIds.has(r.id);
        const sub = r.status === 'error' ? '处理失败' : ('σmax ' + fmt(m.peak_stress_MPa, 0) + ' MPa · ε ' + fmt(m.peak_strain_pct, 1) + '%');
        const title = (r.messages || []).join('；');
        html += '<div class="sample-row ' + (active ? 'active' : '') + '" data-id="' + esc(r.id) + '" title="' + esc(title) + '">' +
          '<input class="sample-check" type="checkbox" ' + (checked ? 'checked' : '') + ' aria-label="选择 ' + esc(r.id) + '">' +
          '<div class="sample-main"><span class="sample-id">' + esc(r.id) + '</span><span class="sample-sub">' + sub + '</span></div>' +
          '<span class="status-pill ' + r.status + '">' + (STATUS_LABEL[r.status] || r.status) + '</span></div>';
      });
      html += '</div>';
    });
    el.innerHTML = html || '<div class="empty-state">数据目录中没有可配对的应力/应变样品。</div>';
    $('#sampleCount').textContent = String(count);
  }

  function renderKPIs() {
    const el = $('#kpiRow');
    const s = activeSample();
    function card(label, num, unit, sub, color, digits) {
      const n = numOrNull(num);
      return '<div class="kpi-card" style="--kc:' + color + '">' +
        '<div class="kpi-label">' + label + '</div>' +
        '<div class="kpi-value"><span class="num' + (n === null ? ' null' : '') + '">' + (n === null ? '—' : fmt(n, digits)) + '</span><span class="unit">' + unit + '</span></div>' +
        '<div class="kpi-sub" title="' + esc(sub) + '">' + esc(sub) + '</div></div>';
    }
    if (!s) { el.innerHTML = ''; return; }
    const m = s.metrics || {};
    const ef = m.elastic_fit || {};
    const j = (s.strain && s.strain.jitter) || {};
    const modOv = (s.meta && s.meta.modulus_override) || null;
    const fitStressSub = (ef.s_min_mpa != null && ef.s_max_mpa != null) ? (' · 应力 ' + fmt(ef.s_min_mpa, 0) + '–' + fmt(ef.s_max_mpa, 0) + ' MPa') : '';
    const fitSub = m.E_GPa != null ? ('拟合区间 ' + fmt(ef.e_min_pct, 2) + '–' + fmt(ef.e_max_pct, 2) + ' %' + fitStressSub + ' · R² ' + fmt(ef.r2, 3) + (modOv ? ' · 本样品框选' : '')) : '尚无弹性拟合结果';
    const yieldOffset = state.params.yield_offset_pct != null ? state.params.yield_offset_pct : 0.2;
    const rpSub = m.Rp02_MPa != null ? (yieldOffset + '% 偏移法 · 对应应变 ' + fmt(m.Rp02_strain_pct, 2) + ' %') : '未找到与偏移线的交点';
    const peakSub = m.peak_stress_MPa != null ? ('对应压缩应变 ' + fmt(m.peak_strain_pct, 2) + ' % · 真应力 ' + fmt(m.true_peak_stress_MPa, 0) + ' MPa') : '';
    const maxStrain = m.max_strain_pct != null ? m.max_strain_pct : m.end_strain_pct;
    const strainSub = '终止应力 ' + fmt(m.end_stress_MPa, 1) + ' MPa · 峰值应变 ' + fmt(m.peak_strain_pct, 2) + ' %';
    const jSub = '抖动下降 ' + fmt(j.strain_jitter_reduction_pct, 1) + ' % · 应力残差 ' + fmt(j.stress_residual_std_mpa, 2) + ' MPa';
    el.innerHTML =
      card('弹性模量 E', m.E_GPa, 'GPa', fitSub, '#2563eb', 1) +
      card('规定塑性压缩强度 Rp0.2', m.Rp02_MPa, 'MPa', rpSub, '#d97706', 1) +
      card('峰值应力 σmax', m.peak_stress_MPa, 'MPa', peakSub, '#dc2626', 1) +
      card('最大压缩应变', maxStrain, '%', strainSub, '#059669', 2) +
      card('应变滤波残差 RMS', j.strain_residual_std_pct, '%', jSub, '#475569', 4);
  }

  function renderSingleInfo() {
    const el = $('#singleInfo');
    const s = activeSample();
    if (!s) { el.innerHTML = '<div class="empty-state">请选择左侧样品</div>'; return; }
    const m = s.metrics || {};
    const sn = s.strain || {};
    const st = s.stress || {};
    const an = sn.anchors || {};
    const j = sn.jitter || {};
    const meta = s.meta || {};
    const fit = m.elastic_fit || {};
    const modOv = (s.meta && s.meta.modulus_override) || null;
    const fitSource = modOv ? '本样品框选' : (state.params.modulus_mode === 'manual' ? '全局手动' : '全局自动');
    const fitStressText = (fit.s_min_mpa != null && fit.s_max_mpa != null)
      ? ('；应力 ' + fmt(fit.s_min_mpa, 1) + '–' + fmt(fit.s_max_mpa, 1) + ' MPa')
      : '';
    const fitRange = fit.e_min_pct != null ? ('应变 ' + fmt(fit.e_min_pct, 3) + '–' + fmt(fit.e_max_pct, 3) + ' %' + fitStressText + '（' + fitSource + '）') : '—';
    const gauges = sn.gauges || [];
    const msgs = s.messages || [];
    const nComplete = gauges.filter(function (g) { return g.complete; }).length;
    let html = '';

    html += '<section class="info-section"><div class="info-title-row"><span class="sid">' + esc(s.id) + '</span><span class="grp">' + esc(s.group) + '</span>' +
      '<span class="info-badge ' + s.status + '">' + (STATUS_LABEL[s.status] || s.status) + '</span></div>';
    if (msgs.length) {
      html += '<div class="msg-box ' + (s.status === 'error' ? 'error' : '') + '"><ul>' + msgs.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('') + '</ul></div>';
    }
    html += '<div class="kv-list" style="margin-top:10px">' +
      kv('峰值应力 / 应变', fmt(m.peak_stress_MPa, 1) + ' MPa @ ' + fmt(m.peak_strain_pct, 2) + ' %') +
      kv('Rp0.2 / 对应应变', fmt(m.Rp02_MPa, 1) + ' MPa @ ' + fmt(m.Rp02_strain_pct, 2) + ' %') +
      kv('弹性模量 E', fmt(m.E_GPa, 1) + ' GPa（R² ' + fmt(fit.r2, 3) + '）') +
      kv('弹性拟合区间', fitRange) +
      kv('终止应力 / 应变', fmt(m.end_stress_MPa, 1) + ' MPa @ ' + fmt(m.end_strain_pct, 2) + ' %') +
      kv('真峰值应力 / 真应变', fmt(m.true_peak_stress_MPa, 1) + ' MPa @ ' + fmt(m.true_peak_strain_pct, 2) + ' %') +
      kv('截面积 · 应力时长', fmt(meta.area_mm2, 2) + ' mm² · ' + fmt(meta.duration_s, 1) + ' s') +
      '</div></section>';

    html += '<section class="info-section"><div class="info-head"><h3>时间对齐</h3><span class="info-badge">' + esc(MODE_LABEL[an.mode] || an.mode || '—') + '</span></div>' +
      '<div class="anchor-strip">' +
      '<div class="anchor-cell"><b>' + fmt(an.onset_s, 1) + ' s</b><span>应变起载点</span></div>' +
      '<div class="anchor-cell"><b>' + fmt(an.break_s, 1) + ' s</b><span>应变失稳点</span></div>' +
      '<div class="anchor-cell"><b>×' + fmt(an.scale, 3) + '</b><span>时间伸缩系数</span></div>' +
      '</div><div class="kv-list" style="margin-top:9px">' +
      kv('应力时间轴', (st.n != null ? st.n : '—') + ' 点 · ' + fmt(st.fs_hz, 2) + ' Hz' + (st.clock && st.clock.quantized ? ' · 量化时间已重建' : '')) +
      kv('应力载荷起点', fmt(an.stress_start_s, 2) + ' s' + (an.stress_start_overridden ? '（手动）' : (an.stress_start_detected === false ? '（未检测）' : '')) + (an.stress_start_overridden && an.stress_start_auto_s != null ? '，自动 ' + fmt(an.stress_start_auto_s, 2) + ' s' : '')) +
      kv('应变起点 / 导数起点', fmt(an.onset_s, 2) + ' s' + (an.onset_overridden ? '（手动，自动 ' + fmt(an.onset_auto_s, 2) + ' s）' : '') + ' / ' + fmt(an.strain_jump_s, 2) + ' s') +
      kv('起点差（映射后应变 − 应力）', fmt(an.start_mismatch_s, 2) + ' s') +
      kv('附加时间偏移', fmt(an.time_offset_s, 2) + ' s') +
      kv('Toe 零点平移', fmt(sn.toe_shift_pct, 3) + ' %') +
      kv('多标距融合', sn.fusion === 'mean' ? '平均值' : '中位数') +
      '</div></section>';

    html += '<section class="info-section"><div class="info-head"><h3>虚拟引伸计（' + gauges.length + ' 条）</h3><span class="info-badge ' + (gauges.length && nComplete === gauges.length ? 'ok' : 'warn') + '">' + nComplete + ' / ' + gauges.length + ' 完整</span></div><div class="gauge-list">';
    gauges.forEach(function (g, gi) {
      const bad = !g.complete;
      const gColor = SS.GAUGE_COLORS[gi % SS.GAUGE_COLORS.length];
      const metaParts = [g.n_rows + ' 行', 'dt ' + fmt(g.sample_dt_s, 3) + ' s', '失稳 ' + fmt(g.break_s, 1) + ' s', '基线 ' + fmt(g.baseline_pct, 3) + '%'];
      if (g.n_outliers) metaParts.push('去毛刺 ' + g.n_outliers);
      const srcLine = '取值列：' + (g.strain_col || '应变值（%）列');
      const truncLine = (g.file_last_pct != null && g.used_last_pct != null && Math.abs(g.file_last_pct - g.used_last_pct) > 0.02)
        ? ('失稳截断 G 列 ' + fmt(g.used_last_pct, 3) + '% → 文件末值 ' + fmt(g.file_last_pct, 3) + '%（末值不采用）') : '';
      html += '<div class="gauge-item ' + (bad ? 'bad' : '') + '"><div class="g-main"><div class="g-name"><span class="gauge-dot" style="background:' + gColor + '"></span>' + esc(g.name) + '</div>' +
        '<div class="g-meta">' + esc(srcLine) + '</div>' +
        '<div class="g-meta">' + esc(metaParts.join(' · ')) + '</div>' +
        (truncLine ? '<div class="g-meta">' + esc(truncLine) + '</div>' : '') +
        (g.reason ? '<div class="g-meta">' + esc(g.reason) + '</div>' : '') +
        '</div><span class="gauge-flag ' + (bad ? 'bad' : 'ok') + '">' + (bad ? '不完整' : (g.included_in_fusion === false ? '未融合' : '已融合')) + '</span></div>';
    });
    html += '</div></section>';

    const reduction = Math.max(0, Math.min(100, numOrNull(j.strain_jitter_reduction_pct) || 0));
    html += '<section class="info-section"><div class="info-head"><h3>滤波质量</h3><span class="info-badge">' + esc(smootherShort(state.params)) + '</span></div>' +
      '<div class="jitter-grid">' +
      '<div class="jitter-cell"><b>' + fmt(j.strain_residual_std_pct, 4) + ' %</b><span>应变残差 RMS</span></div>' +
      '<div class="jitter-cell"><b>' + fmt(j.strain_jitter_reduction_pct, 1) + ' %</b><span>应变抖动下降</span></div>' +
      '<div class="jitter-cell"><b>' + fmt(j.stress_residual_std_mpa, 3) + ' MPa</b><span>应力残差 RMS</span></div>' +
      '<div class="jitter-cell"><b>' + fmt(j.stress_jitter_reduction_pct, 1) + ' %</b><span>应力抖动下降</span></div>' +
      '</div><div class="bar-track"><div class="bar-fill" style="width:' + reduction + '%"></div></div>' +
      '<p class="field-hint" style="margin-top:6px">残差 RMS = 原始信号与平滑曲线之差的样本标准差；抖动下降 = 高频粗糙度的相对降幅；全程起伏 = 0.05–0.8 Hz 低频起伏 RMS。</p>' +
      (sn.adaptive_enhance && sn.adaptive_enhance.enabled
        ? '<p class="field-hint" style="margin-top:4px">全程自适应强化：' + (sn.adaptive_enhance.lambda != null
            ? 'Whittaker λ=' + Number(sn.adaptive_enhance.lambda).toExponential(1) + '，0.05–0.8 Hz 起伏 ' + fmt(sn.adaptive_enhance.wiggle_before_pct, 4) + ' % → ' + fmt(sn.adaptive_enhance.wiggle_after_pct, 4) + ' %'
            : '基础曲线已满足目标起伏，无需叠加') + '。</p>'
        : '') + '</section>';

    if (!msgs.length && s.log && s.log.length) {
      html += '<section class="info-section"><div class="info-head"><h3>处理日志</h3><span class="info-badge">' + s.log.length + ' 条</span></div>' +
        '<div class="log-box" style="margin-top:0">' + logHtml(s.log) + '</div></section>';
    }
    el.innerHTML = html;
  }

  /* ------------------------------------------- box-select elastic-fit range */
  function fitLayer() { return $('#singleSelectLayer'); }
  function fitRectEl() { return $('#singleSelectRect'); }
  function fitHint(text) { const el = $('#singleSelectHint'); if (el) el.textContent = text; }
  function fitClamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function modulusOverrideFor(id) {
    const ov = state.params && state.params.modulus_overrides;
    return (id && ov && typeof ov === 'object' && Object.prototype.hasOwnProperty.call(ov, id)) ? ov[id] : null;
  }
  function fitGrid() {
    const chart = state.charts.single;
    if (!chart) return null;
    try {
      const model = chart.getModel();
      const gridModel = model.getComponent('grid', 0);
      const cs = gridModel && gridModel.coordinateSystem;
      if (!cs || typeof cs.getRect !== 'function') return null;
      const rect = cs.getRect();
      if (!rect || !Number.isFinite(rect.x) || !Number.isFinite(rect.width)) return null;
      return { x: rect.x, y: rect.y, width: rect.width, height: rect.height };
    } catch (e) { return null; }
  }
  function fitPoint(e) {
    const layer = fitLayer();
    if (!layer) return { x: 0, y: 0 };
    const r = layer.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }
  function fitStrainAtPixel(px) {
    const chart = state.charts.single;
    const grid = fitGrid();
    if (!chart || !grid || typeof chart.convertFromPixel !== 'function') return null;
    const out = chart.convertFromPixel({ gridIndex: 0 }, [px, grid.y + grid.height / 2]);
    return (out && Number.isFinite(Number(out[0]))) ? Number(out[0]) : null;
  }
  function fitStressAtPixel(py) {
    const chart = state.charts.single;
    const grid = fitGrid();
    if (!chart || !grid || typeof chart.convertFromPixel !== 'function') return null;
    const out = chart.convertFromPixel({ gridIndex: 0 }, [grid.x + grid.width / 2, py]);
    return (out && Number.isFinite(Number(out[1]))) ? Number(out[1]) : null;
  }
  function fitPixelAtStrain(strain) {
    const chart = state.charts.single;
    if (!chart || typeof chart.convertToPixel !== 'function') return null;
    const out = chart.convertToPixel({ gridIndex: 0 }, [strain, 0]);
    return (out && Number.isFinite(Number(out[0]))) ? Number(out[0]) : null;
  }
  function fitPixelAtStress(stress) {
    const chart = state.charts.single;
    if (!chart || typeof chart.convertToPixel !== 'function') return null;
    const out = chart.convertToPixel({ gridIndex: 0 }, [0, stress]);
    return (out && Number.isFinite(Number(out[1]))) ? Number(out[1]) : null;
  }
  function fitSyncButtons() {
    const fs = state.fitSelect;
    const sel = $('#btnSelectElastic');
    if (sel) {
      sel.classList.toggle('active', !!fs.active);
      sel.textContent = fs.active ? '退出框选' : '框选弹性区间';
    }
    const ref = $('#btnRefreshFit');
    if (ref) {
      const p = fs.pending;
      ref.disabled = !p;
      ref.classList.toggle('accent', !!p);
      ref.title = p
        ? '按框选区域（应变 ' + p.eMin.toFixed(3) + '–' + p.eMax.toFixed(3) + ' %' + (p.sMin != null ? '，应力 ' + p.sMin.toFixed(1) + '–' + p.sMax.toFixed(1) + ' MPa' : '') + '）重新拟合当前样品（' + (state.activeId || '—') + '）的弹性线与 Rp0.2，不影响其他样品'
        : '先在图上框选弹性区间，再点击此按钮重新拟合当前样品';
    }
    const clear = $('#btnClearElastic');
    if (clear) {
      const has = !!(state.activeId && modulusOverrideFor(state.activeId));
      clear.disabled = !has;
      clear.title = has
        ? '清除当前样品 ' + state.activeId + ' 的框选区间，恢复使用左侧全局拟合设置'
        : '当前样品没有框选区间';
    }
  }
  function fitDrawPendingRect() {
    const rect = fitRectEl();
    const fs = state.fitSelect;
    if (!rect) return;
    if (!fs.active || !fs.pending) { rect.style.display = 'none'; return; }
    const grid = fitGrid();
    const p = fs.pending;
    const xA = fitPixelAtStrain(p.eMin);
    const xB = fitPixelAtStrain(p.eMax);
    if (!grid || xA == null || xB == null) { rect.style.display = 'none'; return; }
    const left = Math.max(grid.x, Math.min(xA, xB));
    const right = Math.min(grid.x + grid.width, Math.max(xA, xB));
    let top = grid.y, bottom = grid.y + grid.height;
    if (p.sMin != null && p.sMax != null) {
      const yA = fitPixelAtStress(p.sMin);
      const yB = fitPixelAtStress(p.sMax);
      if (yA == null || yB == null) { rect.style.display = 'none'; return; }
      top = Math.max(grid.y, Math.min(yA, yB));
      bottom = Math.min(grid.y + grid.height, Math.max(yA, yB));
    }
    rect.style.display = 'block';
    // The selection layer covers the entire chart container, so rectangle
    // positions are chart pixel coordinates (do NOT subtract the grid offset).
    rect.style.left = left + 'px';
    rect.style.top = top + 'px';
    rect.style.width = Math.max(0, right - left) + 'px';
    rect.style.height = Math.max(0, bottom - top) + 'px';
  }
  function fitCancel() {
    const fs = state.fitSelect;
    fs.active = false;
    fs.pending = null;
    fs.dragging = false;
    fs.startPx = null;
    fs.pointerId = null;
    const layer = fitLayer();
    if (layer) layer.classList.add('hidden');
    const rect = fitRectEl();
    if (rect) rect.style.display = 'none';
    fitHint('在坐标网格内按住鼠标左键拖动，框选弹性段：只用矩形内的数据点（应变+应力同时满足）；仅作用于当前样品');
    fitSyncButtons();
  }
  function fitToggleMode() {
    const fs = state.fitSelect;
    if (fs.active) { fitCancel(); return; }
    const s = activeSample();
    if (!s || !s.curve) { toast('请先选择有数据的样品', 'warn'); return; }
    // Engineering stress-strain is required: ring strain (true curve) is not the
    // coordinate system used by the elastic-fit parameters.
    if (state.singleOpts.trueCurve) {
      state.singleOpts.trueCurve = false;
      const tc = $('#singleToolbar input[data-opt="trueCurve"]');
      if (tc) tc.checked = false;
      saveViewOptions();
      renderSingleChart();
    }
    if (!state.charts.single || !fitGrid()) { toast('图表尚未准备好，请稍后再试', 'warn'); return; }
    fs.active = true;
    fs.pending = null;
    fs.dragging = false;
    fs.startPx = null;
    const layer = fitLayer();
    if (layer) layer.classList.remove('hidden');
    const rect = fitRectEl();
    if (rect) rect.style.display = 'none';
    fitHint('在坐标网格内按住鼠标左键拖动，框选弹性段：只用矩形内的数据点（应变+应力同时满足）；仅作用于当前样品');
    fitSyncButtons();
  }
  function fitPointerDown(e) {
    const fs = state.fitSelect;
    if (!fs.active || (e.button !== undefined && e.button !== 0)) return;
    const grid = fitGrid();
    const layer = fitLayer();
    if (!grid || !layer) return;
    const p = fitPoint(e);
    if (p.x < grid.x || p.x > grid.x + grid.width || p.y < grid.y || p.y > grid.y + grid.height) {
      fitHint('请在坐标网格内部开始拖动框选');
      return;
    }
    if (typeof e.preventDefault === 'function') e.preventDefault();
    try { if (typeof layer.setPointerCapture === 'function') layer.setPointerCapture(e.pointerId); } catch (err) { /* optional */ }
    fs.dragging = true;
    fs.pointerId = e.pointerId;
    fs.startPx = p;
    const rect = fitRectEl();
    if (rect) rect.style.display = 'none';
    fitHint('拖动并释放鼠标完成框选（只使用矩形框内的数据点）');
  }
  function fitPointerMove(e) {
    const fs = state.fitSelect;
    if (!fs.active || !fs.dragging || !fs.startPx) return;
    const grid = fitGrid();
    const rect = fitRectEl();
    if (!grid || !rect) return;
    const p = fitPoint(e);
    const x = fitClamp(p.x, grid.x, grid.x + grid.width);
    const y = fitClamp(p.y, grid.y, grid.y + grid.height);
    const x0 = fs.startPx.x, y0 = fs.startPx.y;
    rect.style.display = 'block';
    // x0/x/y are already coordinates relative to the chart container (which is
    // also the overlay's coordinate system), so place the rectangle directly.
    rect.style.left = Math.min(x0, x) + 'px';
    rect.style.top = Math.min(y0, y) + 'px';
    rect.style.width = Math.abs(x - x0) + 'px';
    rect.style.height = Math.abs(y - y0) + 'px';
  }
  function fitPointerUp(e) {
    const fs = state.fitSelect;
    if (!fs.active || !fs.dragging) return;
    fs.dragging = false;
    const layer = fitLayer();
    try { if (layer && typeof layer.releasePointerCapture === 'function') layer.releasePointerCapture(e.pointerId); } catch (err) { /* optional */ }
    const grid = fitGrid();
    if (!grid || !fs.startPx) { fs.startPx = null; fitHint('框选状态已重置，请重新拖动'); fitDrawPendingRect(); return; }
    const p = fitPoint(e);
    const x1 = fitClamp(p.x, grid.x, grid.x + grid.width);
    const y1 = fitClamp(p.y, grid.y, grid.y + grid.height);
    const x0 = fs.startPx.x;
    const y0 = fs.startPx.y;
    fs.startPx = null;
    if (Math.abs(x1 - x0) < 8 || Math.abs(y1 - y0) < 8) {
      fitHint('请拖拽出一个完整的矩形框（宽、高都不能太小）');
      fitDrawPendingRect();
      return;
    }
    const s = activeSample();
    if (!s || !s.metrics) { fitHint('当前样品无效，无法框选'); fitDrawPendingRect(); return; }
    const a = fitStrainAtPixel(Math.min(x0, x1));
    const b = fitStrainAtPixel(Math.max(x0, x1));
    const sa = fitStressAtPixel(Math.min(y0, y1));
    const sb = fitStressAtPixel(Math.max(y0, y1));
    if (a == null || b == null || sa == null || sb == null) { fitHint('无法从图表读取应变/应力值，请重试'); fitDrawPendingRect(); return; }
    let eMin = Math.max(0, Math.min(a, b));
    let eMax = Math.max(a, b);
    const dataMax = numOrNull(s.metrics.max_strain_pct);
    if (eMax <= 0) { fitHint('请框选正应变区域'); fitDrawPendingRect(); return; }
    if (dataMax != null && eMin >= dataMax) { fitHint('框选起点已超过曲线最大应变，请重新选择'); fitDrawPendingRect(); return; }
    if (dataMax != null && eMax > dataMax) eMax = dataMax;
    let sMin = Math.max(0, Math.min(sa, sb));
    let sMax = Math.max(sa, sb);
    if (sMax <= 0) { fitHint('请框选正应力区域'); fitDrawPendingRect(); return; }
    eMin = Math.round(eMin * 1000) / 1000;
    eMax = Math.round(eMax * 1000) / 1000;
    sMin = Math.round(sMin * 100) / 100;
    sMax = Math.round(sMax * 100) / 100;
    if (eMax - eMin < 0.05) { fitHint('框选应变范围太窄（至少 0.05%），请重新选择'); fitDrawPendingRect(); return; }
    if (sMax <= sMin) { fitHint('框选应力范围太窄，请重新选择'); fitDrawPendingRect(); return; }
    // The backend fits only points inside BOTH intervals; give immediate feedback
    // if the drawn rectangle contains too few points.
    const curve = s.curve || {};
    const eArr = curve.strain_comp_pct || [];
    const sigArr = curve.stress_mpa || [];
    let nInside = 0;
    const nCheck = Math.min(eArr.length, sigArr.length);
    for (let k = 0; k < nCheck; k++) {
      const ee = eArr[k], ss = sigArr[k];
      if (typeof ee !== 'number' || typeof ss !== 'number' || !isFinite(ee) || !isFinite(ss)) continue;
      if (ee >= eMin && ee <= eMax && ss >= sMin && ss <= sMax) nInside++;
    }
    if (nInside < 6) {
      fitHint('框选区域内只有 ' + nInside + ' 个数据点（至少需要 6 个才能拟合），请扩大框选范围');
      fitDrawPendingRect();
      return;
    }
    fs.pending = { sampleId: s.id, eMin: eMin, eMax: eMax, sMin: sMin, sMax: sMax };
    fitDrawPendingRect();
    fitHint('已框选 ' + nInside + ' 个数据点：应变 ' + eMin.toFixed(3) + '–' + eMax.toFixed(3) + ' %，应力 ' + sMin.toFixed(1) + '–' + sMax.toFixed(1) + ' MPa；点“刷新拟合”仅对当前样品 ' + s.id + ' 重新计算（不影响其他样品）');
    fitSyncButtons();
  }
  function fitPointerCancel() {
    const fs = state.fitSelect;
    if (!fs.dragging) return;
    fs.dragging = false;
    fs.startPx = null;
    fitDrawPendingRect();
    fitHint(fs.pending ? '已保留上次框选区间' : '已取消框选');
  }
  async function fitApply() {
    const fs = state.fitSelect;
    const p = fs.pending;
    if (!p) { toast('请先在应力–应变图上拖拽框选弹性区间', 'warn'); return; }
    const s = activeSample();
    if (!s || p.sampleId !== s.id) { toast('框选对应的样品已切换，请重新框选', 'warn'); fitCancel(); return; }
    const eMin = p.eMin, eMax = p.eMax;
    const hasStress = p.sMin != null && p.sMax != null;
    const sMin = hasStress ? p.sMin : null;
    const sMax = hasStress ? p.sMax : null;
    // Store as a per-sample override; the global modulus_mode / manual range
    // used by other specimens is left untouched.  The stress bounds make the
    // fit use only data points physically inside the drawn rectangle.
    const overrides = Object.assign({}, state.params.modulus_overrides || {});
    const box = { min_pct: eMin, max_pct: eMax };
    if (hasStress) { box.min_stress_mpa = sMin; box.max_stress_mpa = sMax; }
    overrides[s.id] = box;
    state.params = Object.assign({}, state.params, { modulus_overrides: overrides });
    state.singleOpts.showElastic = true;
    const cb = $('#singleToolbar input[data-opt="showElastic"]');
    if (cb) cb.checked = true;
    saveParamSettings();
    saveViewOptions();
    const boxText = '应变 ' + eMin.toFixed(3) + '–' + eMax.toFixed(3) + ' %' + (hasStress ? '，应力 ' + sMin.toFixed(1) + '–' + sMax.toFixed(1) + ' MPa' : '');
    fitHint('正在按框选区域（' + boxText + '）重新拟合当前样品 ' + s.id + '（不影响其他样品）…');
    fitSyncButtons();
    const ok = await runAnalysis();
    if (ok === true) {
      fitCancel();
      toast('已按框选区域（' + boxText + '）仅对当前样品 ' + s.id + ' 重新拟合弹性线并计算 Rp0.2；其他样品未改变', 'success');
    } else if (ok === false) {
      fitHint('重新拟合失败：请检查区间后重试');
      fitSyncButtons();
    } else {
      fitHint('已有新的计算开始，框选区间仍保留，可再次点击“刷新拟合”');
      fitSyncButtons();
    }
  }
  async function fitClearOverride() {
    const id = state.activeId;
    if (!id || !modulusOverrideFor(id)) { toast('当前样品没有框选区间', 'info'); return; }
    if (state.fitSelect.active || state.fitSelect.pending) fitCancel();
    const overrides = Object.assign({}, state.params.modulus_overrides || {});
    delete overrides[id];
    state.params = Object.assign({}, state.params, { modulus_overrides: overrides });
    saveParamSettings();
    setStatus('正在清除 ' + id + ' 的框选区间并恢复全局拟合设置…', 'busy');
    const ok = await runAnalysis();
    if (ok === true) toast('已清除 ' + id + ' 的框选区间，恢复使用左侧全局拟合设置', 'success');
  }

  /* ---------------------------------------------------------------- charts */
  function getChart(key, domId) {
    if (!state.charts[key]) {
      const dom = document.getElementById(domId);
      if (!dom) return null;
      state.charts[key] = window.echarts.init(dom, null, { renderer: 'canvas' });
    }
    return state.charts[key];
  }
  function setChart(key, domId, option) {
    const ch = getChart(key, domId);
    if (!ch) return;
    const dom = document.getElementById(domId);
    if (dom && dom.offsetWidth > 0) ch.resize();
    ch.setOption(option, true);
  }
  function resizeAllCharts() {
    Object.keys(state.charts).forEach(function (k) {
      try { state.charts[k].resize(); } catch (e) { /* hidden container */ }
    });
  }
  function setViewMeta(text) { $('#viewMeta').textContent = text || ''; }

  function renderSingleChart() {
    const s = activeSample();
    const option = SS.singleOption(s, state.singleOpts, axisForActive());
    setChart('single', 'chartSingle', option);
    setChart('singleStrain', 'chartStrain', SS.strainTimeOption(s, state.singleStrainOpts, axisForActive()));
    updateStrainSmoothMeta(s);
    setChart('startMatch', 'chartStartMatch', SS.startMatchOption(s));
    updateStartMatchMeta(s);
    if (s) setViewMeta(s.id + ' · ' + s.group + ' · ' + (STATUS_LABEL[s.status] || s.status));
    syncAlignFormIfSampleChanged();
    if (state.fitSelect.active) fitDrawPendingRect();
    fitSyncButtons();
  }

  function renderSingleStrainChart() {
    const s = activeSample();
    setChart('singleStrain', 'chartStrain', SS.strainTimeOption(s, state.singleStrainOpts, axisForActive()));
    updateStrainSmoothMeta(s);
  }

  function updateStrainSmoothMeta(s) {
    const label = $('#strainSmoothLabel');
    const note = $('#strainSmoothNote');
    if (!s || !s.curve) { label.textContent = ''; note.innerHTML = ''; return; }
    const j = (s.strain && s.strain.jitter) || {};
    const ae = (s.strain && s.strain.adaptive_enhance) || {};
    label.textContent = '· ' + smootherShort(state.params);
    let extra = '';
    if (ae.enabled) {
      extra = ae.lambda != null
        ? ' 全程自适应强化：Whittaker λ=' + Number(ae.lambda).toExponential(1) + '，0.05–0.8 Hz 起伏 <b>' + fmt(ae.wiggle_before_pct, 4) + ' % → ' + fmt(ae.wiggle_after_pct, 4) + ' %</b>。'
        : ' 全程自适应强化：基础曲线已满足目标起伏，无需叠加。';
    }
    note.innerHTML = '虚线为原始融合应变，实线为当前平滑结果；残差 RMS <b>' + fmt(j.strain_residual_std_pct, 4) + ' %</b>，高频抖动下降 <b>' + fmt(j.strain_jitter_reduction_pct, 1) + ' %</b>。' + extra + ' 上方“过程诊断”可进一步查看应力残差与处理日志。';
  }

  function updateStartMatchMeta(s) {
    const label = $('#startMatchLabel');
    const note = $('#startMatchNote');
    if (!note) return;
    if (!s || !s.curve) { if (label) label.textContent = ''; note.innerHTML = ''; return; }
    const an = (s.strain && s.strain.anchors) || {};
    if (label) label.textContent = an.mode ? ('· ' + (MODE_LABEL[an.mode] || an.mode)) : '';
    const parts = [];
    if (an.stress_start_s != null) parts.push('应力载荷起点 <b>' + fmt(an.stress_start_s, 2) + ' s</b>' + (an.stress_start_overridden ? '（手动）' : ''));
    if (an.onset_s != null) parts.push('应变起点 <b>' + fmt(an.onset_s, 2) + ' s</b>' + (an.onset_overridden ? '（手动）' : ''));
    if (an.strain_jump_s != null) parts.push('导数辅助起点 <b>' + fmt(an.strain_jump_s, 2) + ' s</b>');
    if (an.mapped_onset_s != null) parts.push('映射后应变起点 <b>' + fmt(an.mapped_onset_s, 2) + ' s</b>');
    if (an.start_mismatch_s != null) parts.push('起点差（应变−应力）<b>' + fmt(an.start_mismatch_s, 2) + ' s</b>');
    const needShift = (an.start_adjust_s != null && Math.abs(Number(an.start_adjust_s)) > 0.05);
    let advice = ' 起点已重合（或差值为 0），可对照上方应力–应变曲线核对。';
    if (needShift) {
      advice = ' 把“附加时间偏移”增加 <b>' + fmt(an.start_adjust_s, 2) + ' s</b> 可让起点重合'
        + (an.mode !== 'load' ? '；也可直接把对齐模式切换为“载荷起点对齐”（失稳点仍对齐到试验结束）' : '')
        + '，再用上方应力–应变曲线核对。';
    }
    note.innerHTML = parts.join(' · ') + '。' + advice + ' 图中竖线为起点标记，导数起点仅作辅助。';
  }

  function compareNoteText() {
    const all = (state.result && state.result.results || []).filter(function (r) { return r.status !== 'error'; });
    const sel = selectedSamples();
    let note = '已选 ' + sel.length + ' / ' + all.length + ' 个样品；颜色区分分组';
    if (axisForActive()) note += '；坐标范围跟随当前样品 ' + state.activeId;
    return note;
  }

  function renderCompare() {
    const samples = selectedSamples();
    const option = SS.compareOption(samples, state.compareOpts, groupColor, axisForActive());
    setChart('compare', 'chartCompare', option);
    $('#compareNote').textContent = compareNoteText();
    setViewMeta('已选 ' + samples.length + ' 个样品');
  }

  function renderProcess() {
    const s = activeSample();
    if (!s) {
      setChart('process', 'chartProcess', SS.emptyOption('请选择一个样品'));
      setChart('residual', 'chartResidual', SS.emptyOption(''));
      $('#processLog').innerHTML = '';
      return;
    }
    setChart('process', 'chartProcess', SS.processOption(s));
    setChart('residual', 'chartResidual', SS.residualOption(s));
    const an = (s.strain && s.strain.anchors) || {};
    const st = s.stress || {};
    const msgs = s.messages || [];
    const clock = st.clock || {};
    let html = '<div class="process-head">' +
      '<div class="mini-anchor">起载点 <b>' + fmt(an.onset_s, 1) + ' s</b></div>' +
      '<div class="mini-anchor">失稳点 <b>' + fmt(an.break_s, 1) + ' s</b></div>' +
      '<div class="mini-anchor">时间伸缩 <b>×' + fmt(an.scale, 3) + '</b></div>' +
      '<div class="mini-anchor">应力时钟 <b>' + fmt(st.fs_hz, 2) + ' Hz</b>' + (clock.quantized ? '（已去量化）' : '') + '</div>' +
      '<div class="mini-anchor">融合标距 <b>' + (s.strain && s.strain.n_complete) + ' 路</b></div>' +
      '</div>';
    if (msgs.length) html += '<div class="msg-box"><ul>' + msgs.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('') + '</ul></div>';
    html += '<div class="log-box">' + logHtml(s.log) + '</div>';
    $('#processLog').innerHTML = html;
    setViewMeta(s.id + ' · 对齐与滤波诊断');
  }

  function groupStatsFor(samples, key) {
    const order = [];
    ((state.result.dataset && state.result.dataset.groups) || []).forEach(function (g) { order.push(g.name); });
    samples.forEach(function (s) { if (order.indexOf(s.group) === -1) order.push(s.group); });
    const out = [];
    order.forEach(function (g) {
      const members = samples.filter(function (s) { return s.group === g; });
      if (!members.length) return;
      const vals = [];
      members.forEach(function (s) {
        const v = (s.metrics || {})[key];
        if (v !== null && v !== undefined && Number.isFinite(Number(v))) vals.push(Number(v));
      });
      const n = vals.length;
      const mean = n ? vals.reduce(function (a, b) { return a + b; }, 0) / n : null;
      const std = n > 1 ? Math.sqrt(vals.reduce(function (a, b) { return a + (b - mean) * (b - mean); }, 0) / (n - 1)) : null;
      out.push({ name: g, color: groupColor(g), n: n, mean: mean, std: std, values: vals });
    });
    return out;
  }

  function renderStatsToolbar() {
    if (STATS_METRICS.every(function (m) { return m.key !== state.statsMetric; })) state.statsMetric = STATS_METRICS[0].key;
    $('#statsToolbar').innerHTML = STATS_METRICS.map(function (m) {
      return '<button type="button" class="chip-btn ' + (m.key === state.statsMetric ? 'active' : '') + '" data-metric="' + m.key + '">' + esc(m.label) + '</button>';
    }).join('') + '<span class="toolbar-note">柱高为均值，误差线为 ±1 标准差，黑点为单个样品</span>';
  }

  function renderStats() {
    renderStatsToolbar();
    const samples = selectedSamples();
    const metric = STATS_METRICS.find(function (m) { return m.key === state.statsMetric; }) || STATS_METRICS[0];
    const groups = groupStatsFor(samples, metric.key);
    setChart('stats', 'chartStats', SS.statsOption(metric, groups));
    // table
    const tableEl = $('#statsTable');
    if (!samples.length) {
      tableEl.innerHTML = '<div class="empty-state">请在左侧勾选至少一个样品</div>';
      setViewMeta('分组统计');
      return;
    }
    const tableGroups = groupStatsFor(samples, 'E_GPa');
    let html = '<table class="data-table"><thead><tr><th>指标</th>';
    tableGroups.forEach(function (g) {
      html += '<th><span class="th-dot" style="background:' + g.color + '"></span>' + esc(g.name) + '（n=' + g.n + '）</th>';
    });
    html += '</tr></thead><tbody>';
    TABLE_METRICS.forEach(function (m) {
      html += '<tr><td>' + esc(m.label) + (m.unit ? ' <span style="color:#94a3b8">(' + m.unit + ')</span>' : '') + '</td>';
      tableGroups.forEach(function (g) {
        const st = groupStatsFor(samples, m.key).find(function (x) { return x.name === g.name; });
        if (!st || st.mean === null) { html += '<td>—</td>'; return; }
        let cell = '<b>' + fmt(st.mean, m.digits) + '</b>';
        if (st.n > 1 && st.std !== null) cell += '<span class="sub">± ' + fmt(st.std, m.digits) + ' · n=' + st.n + '</span>';
        else cell += '<span class="sub">n=' + st.n + '</span>';
        html += '<td>' + cell + '</td>';
      });
      html += '</tr>';
    });
    html += '</tbody></table>';
    tableEl.innerHTML = html;
    setViewMeta('分组统计');
  }

  function renderActiveView() {
    const map = { single: 'view-single', compare: 'view-compare', process: 'view-process', stats: 'view-stats' };
    Object.keys(map).forEach(function (k) { document.getElementById(map[k]).classList.toggle('hidden', k !== state.view); });
    $$('#viewTabs .tab').forEach(function (b) { b.classList.toggle('active', b.dataset.view === state.view); });
    if (state.view === 'single') renderSingleChart();
    else if (state.view === 'compare') renderCompare();
    else if (state.view === 'process') renderProcess();
    else if (state.view === 'stats') renderStats();
  }

  function renderAll() {
    renderSampleList();
    renderDatasetInfo();
    renderKPIs();
    renderSingleInfo();
    updateAxisPanel();
    renderActiveView();
    syncCompareToolbarNote();
  }

  function syncCompareToolbarNote() { $('#compareNote').textContent = compareNoteText(); }

  /* -------------------------------------------------------- active/select */
  function setActive(id) {
    if (state.activeId === id) return;
    if (state.fitSelect.active || state.fitSelect.pending) fitCancel();
    state.activeId = id;
    syncAlignFormIfSampleChanged();
    $$('#sampleList .sample-row').forEach(function (row) { row.classList.toggle('active', row.dataset.id === id); });
    renderKPIs();
    renderSingleInfo();
    updateAxisPanel();
    if (state.view === 'single') renderSingleChart();
    else if (state.view === 'compare') renderCompare();
    else if (state.view === 'process') renderProcess();
  }

  function toggleSample(id, checked) {
    if (checked) state.selectedIds.add(id); else state.selectedIds.delete(id);
    renderSampleList();
    syncCompareToolbarNote();
    if (state.view === 'compare') renderCompare();
    else if (state.view === 'stats') renderStats();
  }

  function setAllSelected(flag) {
    if (!state.result) return;
    const ids = (state.result.results || []).filter(function (r) { return r.status !== 'error'; }).map(function (r) { return r.id; });
    state.selectedIds = new Set(flag ? ids : []);
    renderSampleList();
    syncCompareToolbarNote();
    if (state.view === 'compare') renderCompare();
    else if (state.view === 'stats') renderStats();
  }

  /* ---------------------------------------------------------------- modals */
  function openModal(id) {
    const m = document.getElementById(id);
    if (!m) return;
    m.classList.add('open');
    m.setAttribute('aria-hidden', 'false');
  }
  function closeModal(id) {
    const m = document.getElementById(id);
    if (!m) return;
    m.classList.remove('open');
    m.setAttribute('aria-hidden', 'true');
  }

  async function refreshUploadCurrent() {
    const el = $('#uploadCurrent');
    try {
      const l = await api('/api/dataset?source=uploads');
      const st = l.stress_files || [], sr = l.strain_files || [];
      if (!st.length && !sr.length) { el.innerHTML = '<h4>已上传文件</h4><div class="field-hint">暂无上传文件。</div>'; return; }
      const chip = function (kind, f) {
        return '<span class="uc-file">' + esc(f.file) + '<button type="button" data-kind="' + kind + '" data-name="' + encodeURIComponent(f.file) + '" title="移除">×</button></span>';
      };
      el.innerHTML = '<h4>已上传文件（' + (st.length + sr.length) + '）</h4><div class="uc-files">' +
        st.map(function (f) { return chip('stress', f); }).join('') + sr.map(function (f) { return chip('strain', f); }).join('') + '</div>';
    } catch (e) {
      el.innerHTML = '<h4>已上传文件</h4><div class="field-hint">' + esc(e.message) + '</div>';
    }
  }

  function renderFileChips(input, target) {
    const files = Array.from(input.files || []);
    $(target).innerHTML = files.map(function (f) { return '<span class="file-chip">' + esc(f.name) + '</span>'; }).join('');
  }

  async function uploadSelectedFiles() {
    const stressFiles = Array.from($('#stressFiles').files || []);
    const strainFiles = Array.from($('#strainFiles').files || []);
    if (!stressFiles.length && !strainFiles.length) { toast('请先选择要上传的应力或应变文件', 'warn'); return; }
    const btn = $('#btnDoUpload');
    btn.disabled = true;
    const original = btn.textContent;
    btn.textContent = '上传中…';
    try {
      if (stressFiles.length) {
        const fd = new FormData();
        fd.append('kind', 'stress');
        stressFiles.forEach(function (f) { fd.append('files', f, f.name); });
        await api('/api/upload', { method: 'POST', body: fd });
      }
      if (strainFiles.length) {
        const fd = new FormData();
        fd.append('kind', 'strain');
        strainFiles.forEach(function (f) { fd.append('files', f, f.name); });
        await api('/api/upload', { method: 'POST', body: fd });
      }
      toast('上传完成，正在切换到上传数据', 'success');
      closeModal('uploadModal');
      $('#stressFiles').value = '';
      $('#strainFiles').value = '';
      renderFileChips($('#stressFiles'), '#stressUploadList');
      renderFileChips($('#strainFiles'), '#strainUploadList');
      state.selectionInitialized = false;
      state.activeId = null;
      state.params = collectParams();
      const listing = await api('/api/dataset?source=uploads');
      if (!(listing.stress_files || []).length || !(listing.strain_files || []).length) {
        toast('上传数据不完整：需要同时提供应力与应变文件', 'warn', 5000);
        await refreshUploadCurrent();
        return;
      }
      state.dataset = listing;
      state.source = 'uploads';
      updateSourceSwitch();
      renderDatasetInfo();
      renderDimensionInputs();
      migrateLegacyAlignOverrides();
      await runAnalysis();
    } catch (e) {
      toast(e.message, 'error', 6500);
    } finally {
      btn.disabled = false;
      btn.textContent = original;
    }
  }

  async function deleteUpload(kind, name) {
    try {
      await api('/api/upload?kind=' + encodeURIComponent(kind) + '&name=' + encodeURIComponent(name), { method: 'DELETE' });
      await refreshUploadCurrent();
      if (state.source === 'uploads') {
        const l = await api('/api/dataset?source=uploads');
        if (!(l.stress_files || []).length || !(l.strain_files || []).length) {
          state.source = 'raw';
          state.selectionInitialized = false;
          state.activeId = null;
          state.params = collectParams();
          await loadDataset('raw');
          toast('上传数据已不完整，已切回本地目录', 'warn');
          await runAnalysis();
        } else {
          state.dataset = l;
          renderDimensionInputs();
          migrateLegacyAlignOverrides();
          await runAnalysis();
        }
      }
    } catch (e) {
      toast(e.message, 'error', 6000);
    }
  }

  function openExportModal() {
    if (!state.result) { toast('结果尚未加载完成', 'warn'); return; }
    const n = (state.result.results || []).length;
    $('#exportSub').textContent = '导出当前数据源与参数下的全部 ' + n + ' 个样品；文件保存在本地 output/exports/ 目录中。';
    $('#exportResult').innerHTML = '';
    $('#exportHint').textContent = '';
    openModal('exportModal');
  }

  async function doExport() {
    const formats = $$('#exportFormats input:checked').map(function (el) { return el.value; });
    if (!formats.length) { toast('请至少选择一种导出格式', 'warn'); return; }
    const btn = $('#btnDoExport');
    const original = btn.textContent;
    btn.disabled = true;
    btn.textContent = '正在生成…';
    $('#exportHint').textContent = '正在分析并写入文件…';
    try {
      const res = await api('/api/export', {
        method: 'POST',
        body: { source: state.source, params: state.params, formats: formats }
      });
      const icons = { xlsx: 'XLS', csv: 'CSV', figure: 'PNG', json: 'JSON' };
      let html = '<div class="export-done">✓ 已生成 ' + res.files.length + ' 个文件（' + res.n_samples + ' 个样品）</div>';
      res.files.forEach(function (f) {
        html += '<a class="export-file" href="' + f.url + '" download>' +
          '<span class="ef-icon">' + (icons[f.kind] || 'FILE') + '</span>' +
          '<span class="ef-main"><span class="ef-name">' + esc(f.name) + '</span><span class="ef-meta">' + fmtSize(f.size) + '</span></span>' +
          '<span class="ef-dl">下载 ↓</span></a>';
      });
      html += '<div class="field-hint">输出目录：' + esc(res.dir) + '</div>';
      $('#exportResult').innerHTML = html;
      $('#exportHint').textContent = '';
      toast('导出完成', 'success');
    } catch (e) {
      toast(e.message, 'error', 6500);
      $('#exportHint').textContent = '';
    } finally {
      btn.disabled = false;
      btn.textContent = original;
    }
  }

  /* ---------------------------------------------------------------- events */
  function bindEvents() {
    // Tabs
    $('#viewTabs').addEventListener('click', function (e) {
      const btn = e.target.closest('.tab');
      if (!btn) return;
      if (state.fitSelect.active || state.fitSelect.pending) fitCancel();
      state.view = btn.dataset.view;
      renderActiveView();
    });

    // sample list
    $('#sampleList').addEventListener('click', function (e) {
      const row = e.target.closest('.sample-row');
      if (!row) return;
      const id = row.dataset.id;
      if (e.target.classList.contains('sample-check')) {
        toggleSample(id, e.target.checked);
      } else {
        setActive(id);
      }
    });
    $('#btnSelectAll').addEventListener('click', function () { setAllSelected(true); });
    $('#btnSelectNone').addEventListener('click', function () { setAllSelected(false); });

    // params
    $('#paramForm').addEventListener('input', onParamChanged);
    $('#paramForm').addEventListener('change', onParamChanged);
    const btnClearAlign = $('#btnClearAlign');
    if (btnClearAlign) btnClearAlign.addEventListener('click', clearActiveAlignOverride);
    const dimensionList = $('#dimensionList');
    if (dimensionList) dimensionList.addEventListener('input', onDimensionChanged);
    $('#btnResetParams').addEventListener('click', function () {
      if (!state.config) return;
      state.params = Object.assign({}, state.config.default_params);
      saveParamSettings();
      syncFormFromParams();
      setStatus('已恢复默认参数，正在重新计算…', 'busy');
      scheduleAnalysis(80);
    });

    // source
    $('#sourceSwitch').addEventListener('click', function (e) {
      const btn = e.target.closest('button[data-source]');
      if (!btn) return;
      switchSource(btn.dataset.source);
    });

    // chart toolbar chips
    $('#singleToolbar').addEventListener('change', function (e) {
      const el = e.target.closest('input[data-opt]');
      if (!el) return;
      if (el.dataset.opt === 'trueCurve' && el.checked && (state.fitSelect.active || state.fitSelect.pending)) fitCancel();
      state.singleOpts[el.dataset.opt] = el.checked;
      saveViewOptions();
      renderSingleChart();
    });
    // box-select elastic-fit range + refresh yield
    const btnSelectElastic = $('#btnSelectElastic');
    if (btnSelectElastic) btnSelectElastic.addEventListener('click', fitToggleMode);
    const btnRefreshFit = $('#btnRefreshFit');
    if (btnRefreshFit) btnRefreshFit.addEventListener('click', fitApply);
    const btnClearElastic = $('#btnClearElastic');
    if (btnClearElastic) btnClearElastic.addEventListener('click', fitClearOverride);
    const selectLayer = $('#singleSelectLayer');
    if (selectLayer) {
      selectLayer.addEventListener('pointerdown', fitPointerDown);
      selectLayer.addEventListener('pointermove', fitPointerMove);
      selectLayer.addEventListener('pointerup', fitPointerUp);
      selectLayer.addEventListener('pointercancel', fitPointerCancel);
    }
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && (state.fitSelect.active || state.fitSelect.pending)) fitCancel();
    });
    $('#btnAxisPanel').addEventListener('click', toggleAxisPanel);
    $('#btnAxisClose').addEventListener('click', function () { if (!$('#axisPanel').classList.contains('hidden')) toggleAxisPanel(); });
    $('#btnAxisReset').addEventListener('click', resetAxisForActive);
    $('#btnAxisApplyAll').addEventListener('click', applyAxisToAll);
    $('#axisPanel').addEventListener('change', function (e) {
      if (e.target.classList.contains('axis-input')) applyAxisInputs();
    });
    $('#axisPanel').addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && e.target.classList.contains('axis-input')) { e.preventDefault(); e.target.blur(); }
    });
    $('#strainSmoothToolbar').addEventListener('change', function (e) {
      const el = e.target.closest('input[data-opt]');
      if (!el) return;
      state.singleStrainOpts[el.dataset.opt] = el.checked;
      saveViewOptions();
      renderSingleStrainChart();
    });
    $('#compareToolbar').addEventListener('change', function (e) {
      const el = e.target.closest('input[data-opt]');
      if (!el) return;
      state.compareOpts[el.dataset.opt] = el.checked;
      saveViewOptions();
      renderCompare();
    });
    $('#statsToolbar').addEventListener('click', function (e) {
      const btn = e.target.closest('button[data-metric]');
      if (!btn) return;
      state.statsMetric = btn.dataset.metric;
      renderStats();
    });

    // modal openers
    $('#btnHelp').addEventListener('click', function () { openModal('helpModal'); });
    $('#btnExportOpen').addEventListener('click', openExportModal);
    $('#btnUploadOpen').addEventListener('click', function () {
      openModal('uploadModal');
      renderFileChips($('#stressFiles'), '#stressUploadList');
      renderFileChips($('#strainFiles'), '#strainUploadList');
      refreshUploadCurrent();
    });
    // modal closers
    $$('.modal [data-close]').forEach(function (b) { b.addEventListener('click', function () { closeModal(b.dataset.close); }); });
    $$('.modal').forEach(function (m) {
      m.addEventListener('mousedown', function (e) { if (e.target === m) closeModal(m.id); });
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') $$('.modal.open').forEach(function (m) { closeModal(m.id); });
    });

    // export
    $('#btnDoExport').addEventListener('click', doExport);

    // upload
    $('#stressFiles').addEventListener('change', function () { renderFileChips($('#stressFiles'), '#stressUploadList'); });
    $('#strainFiles').addEventListener('change', function () { renderFileChips($('#strainFiles'), '#strainUploadList'); });
    $('#btnDoUpload').addEventListener('click', uploadSelectedFiles);
    $('#btnClearUploads').addEventListener('click', async function () {
      if (!window.confirm('确定清空全部上传数据吗？此操作不可撤销。')) return;
      try {
        await api('/api/uploads/clear', { method: 'POST' });
        await refreshUploadCurrent();
        toast('上传数据已清空', 'success');
        if (state.source === 'uploads') {
          state.source = 'raw';
          state.selectionInitialized = false;
          state.activeId = null;
          state.params = collectParams();
          await loadDataset('raw');
          await runAnalysis();
        }
      } catch (e) { toast(e.message, 'error', 6000); }
    });
    $('#uploadCurrent').addEventListener('click', function (e) {
      const btn = e.target.closest('button[data-kind]');
      if (!btn) return;
      deleteUpload(btn.dataset.kind, decodeURIComponent(btn.dataset.name));
    });
    // drag & drop on upload boxes
    $$('.upload-box').forEach(function (box) {
      box.addEventListener('dragover', function (e) { e.preventDefault(); box.classList.add('drag'); });
      box.addEventListener('dragleave', function () { box.classList.remove('drag'); });
      box.addEventListener('drop', function (e) {
        e.preventDefault();
        box.classList.remove('drag');
        const input = box.querySelector('input[type="file"]');
        if (!input) return;
        try {
          const dt = new DataTransfer();
          Array.from(e.dataTransfer.files || []).forEach(function (f) { dt.items.add(f); });
          input.files = dt.files;
          renderFileChips(input, box.dataset.kind === 'stress' ? '#stressUploadList' : '#strainUploadList');
        } catch (err) { /* ignore */ }
      });
    });

    // resize
    let resizeTimer = null;
    window.addEventListener('resize', function () {
      if (resizeTimer) clearTimeout(resizeTimer);
      resizeTimer = setTimeout(function () {
        resizeAllCharts();
        if (state.fitSelect.active) fitDrawPendingRect();
      }, 140);
    });
  }

  function syncToolbarCheckboxes() {
    $$('#singleToolbar input[data-opt]').forEach(function (el) { el.checked = !!state.singleOpts[el.dataset.opt]; });
    $$('#strainSmoothToolbar input[data-opt]').forEach(function (el) { el.checked = !!state.singleStrainOpts[el.dataset.opt]; });
    $$('#compareToolbar input[data-opt]').forEach(function (el) { el.checked = !!state.compareOpts[el.dataset.opt]; });
  }

  async function init() {
    bindEvents();
    try {
      state.config = await api('/api/config');
      document.getElementById('appVersion').textContent = 'v' + state.config.version;
      buildSelects();
      state.params = Object.assign({}, state.config.default_params);
      loadParamSettings();
      loadViewOptions();
      syncFormFromParams();
      syncToolbarCheckboxes();
      loadAxisSettings();
      setStatus('正在读取数据目录…', 'busy');
      await loadDataset('raw');
      if (!(state.dataset.stress_files || []).length || !(state.dataset.strain_files || []).length) {
        setStatus('请导入应力和应变文件', 'ok');
        openModal('uploadModal');
        refreshUploadCurrent();
        return;
      }
      await runAnalysis();
    } catch (e) {
      setStatus('初始化失败：' + e.message, 'error');
      toast(e.message, 'error', 8000);
    }
  }

  document.addEventListener('DOMContentLoaded', init);
})(window);
