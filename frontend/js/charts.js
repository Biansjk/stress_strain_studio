/* global echarts */
/* ==========================================================================
 * Chart builders for Stress–Strain Studio (ECharts 5)
 * ========================================================================== */
(function (global) {
  'use strict';

  const GROUP_COLORS = {
    '原始': '#2563eb',
    'B组': '#dc2626',
    'C组': '#059669',
    '未分组': '#64748b'
  };
  const GAUGE_COLORS = ['#f59e0b', '#8b5cf6', '#db2777', '#0d9488', '#64748b'];
  const C = {
    text: '#334155', muted: '#64748b', faint: '#94a3b8', grid: '#e8edf4',
    axis: '#cbd5e1', primary: '#2563eb', red: '#dc2626', amber: '#d97706', green: '#059669'
  };

  function num(v) {
    if (v === null || v === undefined || v === '') return null;
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }

  function fmt(v, digits) {
    const n = num(v);
    if (n === null) return '—';
    if (digits !== undefined) return n.toFixed(digits);
    const a = Math.abs(n);
    if (a === 0) return '0';
    if (a < 0.01) return n.toFixed(4);
    if (a < 1) return n.toFixed(3);
    if (a < 100) return n.toFixed(2);
    return n.toFixed(1);
  }

  function groupColor(group) {
    return GROUP_COLORS[group] || '#64748b';
  }

  function pairs(xs, ys) {
    if (!xs || !ys) return [];
    const n = Math.min(xs.length, ys.length);
    const out = [];
    for (let i = 0; i < n; i++) {
      const x = num(xs[i]);
      const y = num(ys[i]);
      if (x !== null && y !== null) out.push([x, y]);
    }
    return out;
  }

  function axisType(name, extra) {
    return Object.assign({
      type: 'value',
      name: name || '',
      nameTextStyle: { color: C.muted, fontSize: 11.5, padding: [0, 0, 0, 0] },
      nameGap: 12,
      axisLine: { show: true, lineStyle: { color: C.axis } },
      axisTick: { show: false },
      axisLabel: { color: C.muted, fontSize: 11, margin: 10 },
      splitLine: { lineStyle: { color: C.grid, type: 'dashed', width: 1 } },
      axisPointer: { lineStyle: { color: '#94a3b8', type: 'dashed' } }
    }, extra || {});
  }

  function applyRange(axisOption, min, max) {
    if (min !== null && min !== undefined) axisOption.min = min;
    if (max !== null && max !== undefined) axisOption.max = max;
    return axisOption;
  }

  function tooltipBase(extra) {
    return Object.assign({
      backgroundColor: 'rgba(15, 23, 42, 0.93)',
      borderWidth: 0,
      padding: [9, 12],
      textStyle: { color: '#f8fafc', fontSize: 11.5, fontFamily: 'Segoe UI, Microsoft YaHei, sans-serif' },
      extraCssText: 'border-radius:10px;box-shadow:0 10px 24px rgba(15,23,42,.25);max-width:420px;',
      confine: true
    }, extra || {});
  }

  function axisTooltip(params, xTitle, unitBySeries) {
    if (!params || !params.length) return '';
    let html = '<div style="font-weight:650;margin-bottom:5px;color:#cbd5e1">' + (xTitle || '') + '</div>';
    params.forEach(function (p) {
      let val = p.value;
      if (Array.isArray(val)) val = val[1];
      if (val === null || val === undefined || Number.isNaN(Number(val))) return;
      const unit = (unitBySeries && unitBySeries[p.seriesName]) || '';
      html += '<div style="display:flex;justify-content:space-between;gap:18px;align-items:center;margin-top:2px">' +
        '<span style="display:inline-flex;align-items:center;gap:6px">' + p.marker + '<span>' + p.seriesName + '</span></span>' +
        '<b style="font-variant-numeric:tabular-nums">' + fmt(val) + ' ' + unit + '</b></div>';
    });
    return html;
  }

  function emptyOption(text) {
    return {
      animation: false,
      graphic: {
        type: 'text', left: 'center', top: 'middle',
        style: { text: text || '暂无可显示的数据', fill: '#94a3b8', fontSize: 13, fontFamily: 'Microsoft YaHei, sans-serif' }
      },
      xAxis: { show: false }, yAxis: { show: false }, series: []
    };
  }

  function toolbox() {
    return {
      right: 6, top: 0, itemSize: 14, iconStyle: { borderColor: C.faint },
      feature: {
        saveAsImage: { title: '保存为图片', pixelRatio: 2, backgroundColor: '#fff' },
        restore: { title: '还原' }
      }
    };
  }

  function legendBase(extra) {
    return Object.assign({
      type: 'scroll', top: 2, left: 4, right: 70, itemWidth: 16, itemHeight: 4, itemGap: 14,
      textStyle: { color: C.text, fontSize: 11.2 },
      pageIconColor: '#64748b', pageIconInactiveColor: '#cbd5e1', pageTextStyle: { color: C.faint, fontSize: 10 }
    }, extra || {});
  }

  function sliderBase() {
    return {
      borderColor: '#e2e8f0', backgroundColor: '#f8fafc', fillerColor: 'rgba(37,99,235,.12)',
      handleStyle: { color: '#2563eb', borderColor: '#2563eb' }, moveHandleSize: 0,
      textStyle: { color: C.faint, fontSize: 10 },
      dataBackground: { lineStyle: { color: '#cbd5e1' }, areaStyle: { color: '#e2e8f0' } },
      selectedDataBackground: { lineStyle: { color: '#93b4f5' }, areaStyle: { color: '#dbe7ff' } }
    };
  }

  /**
   * Shared x/y zoom framework for all cartesian charts.
   *  - inside: wheel / drag acts on the plot (x and y)
   *  - horizontal slider under the grid (x window)
   *  - vertical slider on the right of the grid (y window)
   *  X and Y windows stay independent so either slider can be dragged alone.
   * opts: { grid, x (default true), y: [] | number | false, xBottom, xHeight }
   */
  function zoomConfig(opts) {
    const o = opts || {};
    const grid = o.grid || { top: 40, bottom: 40 };
    const axes = (o.y === undefined || o.y === null || o.y === false) ? [] : (Array.isArray(o.y) ? o.y : [o.y]);
    const hasX = o.x !== false;
    const hasY = axes.length > 0;
    const yIndex = axes.length <= 1 ? (axes.length ? axes[0] : undefined) : axes;
    const out = [];
    // optional initial x window (axis values); other charts keep the full range
    const xWindow = {};
    if (Number.isFinite(Number(o.xStartValue)) && Number.isFinite(Number(o.xEndValue))) {
      xWindow.startValue = Number(o.xStartValue);
      xWindow.endValue = Number(o.xEndValue);
    }
    // Keep x-inside and y-inside as separate components: ECharts syncs a
    // single inside component's x and y windows, which would couple the two
    // sliders; separate components keep the x/y slider windows independent.
    if (hasX) out.push(Object.assign({ type: 'inside', xAxisIndex: 0, filterMode: 'none', throttle: 40 }, xWindow));
    if (hasY) out.push({ type: 'inside', yAxisIndex: yIndex, filterMode: 'none', throttle: 40 });
    if (hasX) {
      out.push(Object.assign(sliderBase(), {
        type: 'slider', xAxisIndex: 0,
        height: o.xHeight || 14, bottom: o.xBottom === undefined ? 10 : o.xBottom
      }, xWindow));
    }
    if (hasY) {
      out.push(Object.assign(sliderBase(), {
        type: 'slider', yAxisIndex: yIndex, orient: 'vertical',
        width: 14, right: 10, top: grid.top, bottom: grid.bottom
      }));
    }
    return out;
  }

  function markerSeries(name, point, color, symbol, labelPos, showLabel) {
    return {
      name: name, type: 'scatter', data: point ? [{ value: point, itemStyle: { color: color } }] : [],
      symbol: symbol, symbolSize: 11, z: 9, silent: false,
      itemStyle: { color: color, borderColor: '#fff', borderWidth: 1.5 },
      label: showLabel ? {
        show: true, position: labelPos || 'right', formatter: name, color: color,
        fontSize: 10.5, fontWeight: 600, distance: 6, textBorderColor: '#fff', textBorderWidth: 2
      } : { show: false },
      tooltip: {
        formatter: function () { return name + ': (' + fmt(point && point[0], 2) + ' %, ' + fmt(point && point[1], 1) + ' MPa)'; }
      }
    };
  }

  /* ------------------------------------------------------------------------
   * 1) single specimen
   * ---------------------------------------------------------------------- */
  function singleOption(sample, opts, axis) {
    if (!sample || !sample.curve) return emptyOption('请选择一个样品');
    const c = sample.curve;
    const o = opts || {};
    const useTrue = !!o.trueCurve;
    const gColor = groupColor(sample.group);
    const m = sample.metrics || {};
    const series = [];
    const units = {};

    if (!useTrue) {
      if (o.showRaw) {
        series.push({
          name: '原始数据', type: 'line', showSymbol: false, connectNulls: false, z: 1,
          data: pairs(c.strain_comp_raw_pct, c.stress_raw_mpa),
          lineStyle: { width: 1.1, color: '#9aa8bd', type: 'dashed', opacity: 0.85 },
          itemStyle: { color: '#9aa8bd' }, emphasis: { disabled: true }, animation: false
        });
        units['原始数据'] = 'MPa';
      }
      if (o.showGauges) {
        (c.gauges || []).forEach(function (g, i) {
          series.push({
            name: (g.name || ('标距' + (i + 1))) + (g.included ? '' : '（不完整）'), type: 'line', showSymbol: false, z: 2,
            data: pairs(g.strain_comp_pct, c.stress_mpa),
            lineStyle: { width: 1.4, color: GAUGE_COLORS[i % GAUGE_COLORS.length], opacity: 0.8 },
            itemStyle: { color: GAUGE_COLORS[i % GAUGE_COLORS.length] }, emphasis: { disabled: true }, animation: false
          });
        });
      }
    }
    const mainSeries = {
      name: useTrue ? '真应力–真应变' : '平滑曲线', type: 'line', showSymbol: false, z: 5, connectNulls: false,
      data: pairs(useTrue ? c.true_strain_pct : c.strain_comp_pct, useTrue ? c.true_stress_mpa : c.stress_mpa),
      lineStyle: { width: 2.6, color: gColor }, itemStyle: { color: gColor }, emphasis: { focus: 'series' },
      animationDuration: 320
    };
    // Show the current elastic-fit strain window (auto or manually boxed) when the
    // elastic fit line is enabled, so the user can see what range was fitted.
    if (!useTrue && o.showElastic && m.elastic_fit && m.elastic_fit.e_min_pct != null && m.elastic_fit.e_max_pct != null) {
      const band2d = (m.elastic_fit.s_min_mpa != null && m.elastic_fit.s_max_mpa != null);
      mainSeries.markArea = {
        silent: true,
        itemStyle: { color: 'rgba(245, 158, 11, 0.12)' },
        label: { show: true, position: 'insideTopLeft', color: '#b45309', fontSize: 10, formatter: '弹性拟合区间' },
        data: band2d
          ? [[{ xAxis: m.elastic_fit.e_min_pct, yAxis: m.elastic_fit.s_min_mpa }, { xAxis: m.elastic_fit.e_max_pct, yAxis: m.elastic_fit.s_max_mpa }]]
          : [[{ xAxis: m.elastic_fit.e_min_pct }, { xAxis: m.elastic_fit.e_max_pct }]]
      };
    }
    series.push(mainSeries);
    units[useTrue ? '真应力–真应变' : '平滑曲线'] = 'MPa';

    if (!useTrue && o.showElastic && m.elastic_fit && m.E_GPa) {
      const fit = m.elastic_fit;
      const x1 = Math.max(0.8, Math.min((fit.e_max_pct || 0.6) * 1.3, (m.peak_strain_pct || 2)));
      const y1 = fit.slope_mpa * (x1 / 100) + fit.intercept_mpa;
      series.push({
        name: '弹性拟合线', type: 'line', showSymbol: false, z: 4,
        data: [[0, fit.intercept_mpa], [x1, y1]],
        lineStyle: { width: 1.4, color: '#f59e0b', type: 'dashed' }, itemStyle: { color: '#f59e0b' },
        tooltip: { formatter: function () { return '弹性拟合: E = ' + fmt(m.E_GPa, 1) + ' GPa, R² = ' + fmt(fit.r2, 3); } },
        animation: false
      });
      units['弹性拟合线'] = 'MPa';
    }

    if (o.showMarkers) {
      if (useTrue) {
        if (m.true_peak_stress_MPa != null) {
          series.push(markerSeries('真峰值', [m.true_peak_strain_pct, m.true_peak_stress_MPa], '#dc2626', 'triangle', 'left', true));
        }
      } else {
        if (m.Rp02_MPa != null) series.push(markerSeries('Rp0.2', [m.Rp02_strain_pct, m.Rp02_MPa], '#d97706', 'diamond', 'right', true));
        if (m.peak_stress_MPa != null) series.push(markerSeries('峰值', [m.peak_strain_pct, m.peak_stress_MPa], '#dc2626', 'triangle', 'left', true));
      }
    }

    const xName = useTrue ? '真应变 (%)' : '压缩应变 (%)';
    const yName = useTrue ? '真应力 (MPa)' : '工程应力 (MPa)';
    const ax = axis || {};
    const xAxisOpt = axisType(xName, {
      nameLocation: 'middle', nameGap: 30, min: function (v) { return Math.min(0, Math.floor((v.min || 0) * 5) / 5); },
      axisLabel: { color: C.muted, fontSize: 11, formatter: function (v) { return fmt(v, Math.abs(v) < 10 ? 1 : 0); } }
    });
    const yAxisOpt = axisType(yName, { nameLocation: 'middle', nameGap: 46, min: 0 });
    applyRange(xAxisOpt, ax.xMin, ax.xMax);
    applyRange(yAxisOpt, ax.yMin, ax.yMax);
    return {
      animationDuration: 300, animationDurationUpdate: 200,
      color: [gColor],
      legend: legendBase({ data: series.map(function (s) { return s.name; }) }),
      toolbox: toolbox(),
      grid: { left: 64, right: 66, top: 62, bottom: 76, containLabel: false },
      tooltip: tooltipBase({
        trigger: 'axis', axisPointer: { type: 'cross', label: { backgroundColor: '#334155', fontSize: 10 } },
        formatter: function (params) {
          if (!params || !params.length) return '';
          const xv = Array.isArray(params[0].value) ? params[0].value[0] : params[0].axisValue;
          const p = params.filter(function (q) { return q.seriesType === 'line'; });
          return axisTooltip(p, xName.replace(' (%)', '') + ' = ' + fmt(xv, 2) + ' %', units);
        }
      }),
      xAxis: xAxisOpt,
      yAxis: yAxisOpt,
      dataZoom: zoomConfig({ grid: { top: 62, bottom: 76 }, y: [0], xBottom: 16, xHeight: 16 }),
      series: series
    };
  }

  /* ------------------------------------------------------------------------
   * 2) multi specimen comparison
   * ---------------------------------------------------------------------- */
  function compareOption(samples, opts, colorOf, axis) {
    const o = opts || {};
    const useTrue = !!o.trueCurve;
    if (!samples || !samples.length) return emptyOption('请在左侧勾选需要对比的样品');
    const series = [];
    const units = {};
    const markerData = [];
    samples.forEach(function (s) {
      if (!s.curve) return;
      const c = s.curve;
      const color = colorOf ? colorOf(s.group) : groupColor(s.group);
      series.push({
        name: s.id, type: 'line', showSymbol: false, z: 3, connectNulls: false,
        data: pairs(useTrue ? c.true_strain_pct : c.strain_comp_pct, useTrue ? c.true_stress_mpa : c.stress_mpa),
        lineStyle: { width: 2.1, color: color }, itemStyle: { color: color },
        emphasis: { focus: 'series', lineStyle: { width: 3.2 } }, animationDuration: 320
      });
      units[s.id] = 'MPa';
      const m = s.metrics || {};
      if (o.showMarkers && !useTrue && m.Rp02_MPa != null) {
        markerData.push({ value: [m.Rp02_strain_pct, m.Rp02_MPa], symbol: 'diamond', symbolSize: 9, itemStyle: { color: color, borderColor: '#fff', borderWidth: 1.2 } });
      } else if (o.showMarkers && useTrue && m.true_peak_stress_MPa != null) {
        markerData.push({ value: [m.true_peak_strain_pct, m.true_peak_stress_MPa], symbol: 'triangle', symbolSize: 9, itemStyle: { color: color, borderColor: '#fff', borderWidth: 1.2 } });
      }
    });
    if (markerData.length) {
      series.push({
        name: useTrue ? '真峰值' : 'Rp0.2', type: 'scatter', data: markerData, z: 8,
        itemStyle: { borderColor: '#fff', borderWidth: 1.2 }, emphasis: { scale: 1.5 },
        tooltip: { formatter: function (p) { return (useTrue ? '真峰值' : 'Rp0.2') + ': (' + fmt(p.value[0], 2) + ' %, ' + fmt(p.value[1], 1) + ' MPa)'; } }
      });
    }
    const xName = useTrue ? '真应变 (%)' : '压缩应变 (%)';
    const yName = useTrue ? '真应力 (MPa)' : '工程应力 (MPa)';
    const ax = axis || {};
    const xAxisOpt = axisType(xName, {
      nameLocation: 'middle', nameGap: 30, min: function (v) { return Math.min(0, Math.floor((v.min || 0) * 5) / 5); },
      axisLabel: { color: C.muted, fontSize: 11 }
    });
    const yAxisOpt = axisType(yName, { nameLocation: 'middle', nameGap: 46, min: 0 });
    applyRange(xAxisOpt, ax.xMin, ax.xMax);
    applyRange(yAxisOpt, ax.yMin, ax.yMax);
    return {
      animationDuration: 300, animationDurationUpdate: 200,
      legend: legendBase({ data: series.map(function (s) { return s.name; }), right: 70 }),
      toolbox: toolbox(),
      grid: { left: 64, right: 66, top: 66, bottom: 78 },
      tooltip: tooltipBase({
        trigger: 'axis', axisPointer: { type: 'cross', label: { backgroundColor: '#334155', fontSize: 10 } },
        formatter: function (params) {
          if (!params || !params.length) return '';
          const xv = Array.isArray(params[0].value) ? params[0].value[0] : params[0].axisValue;
          const p = params.filter(function (q) { return q.seriesType === 'line'; });
          return axisTooltip(p, xName.replace(' (%)', '') + ' = ' + fmt(xv, 2) + ' %', units);
        }
      }),
      xAxis: xAxisOpt,
      yAxis: yAxisOpt,
      dataZoom: zoomConfig({ grid: { top: 66, bottom: 78 }, y: [0], xBottom: 16, xHeight: 16 }),
      series: series
    };
  }

  /* ------------------------------------------------------------------------
   * 3) process diagnostics (dual axis)
   * ---------------------------------------------------------------------- */
  function processOption(sample) {
    if (!sample || !sample.curve) return emptyOption('请选择一个样品');
    const c = sample.curve;
    const units = { '工程应力': 'MPa', '压缩应变（平滑）': '%', '压缩应变（原始）': '%' };
    const series = [
      {
        name: '工程应力', type: 'line', showSymbol: false, yAxisIndex: 0, z: 3,
        data: pairs(c.time_s, c.stress_mpa), lineStyle: { width: 2.1, color: '#1d4ed8' }, itemStyle: { color: '#1d4ed8' },
        emphasis: { focus: 'series' }, animation: false
      },
      {
        name: '压缩应变（原始）', type: 'line', showSymbol: false, yAxisIndex: 1, z: 1,
        data: pairs(c.time_s, c.strain_comp_raw_pct), lineStyle: { width: 1.0, color: '#f2a3a3', opacity: 0.85 },
        itemStyle: { color: '#f2a3a3' }, emphasis: { disabled: true }, animation: false
      },
      {
        name: '压缩应变（平滑）', type: 'line', showSymbol: false, yAxisIndex: 1, z: 4,
        data: pairs(c.time_s, c.strain_comp_pct), lineStyle: { width: 2.2, color: '#dc2626' }, itemStyle: { color: '#dc2626' },
        emphasis: { focus: 'series' }, animation: false
      }
    ];
    return {
      animationDuration: 250,
      legend: legendBase({ data: series.map(function (s) { return s.name; }) }),
      toolbox: toolbox(),
      grid: { left: 64, right: 108, top: 48, bottom: 64 },
      tooltip: tooltipBase({
        trigger: 'axis', axisPointer: { type: 'cross', label: { backgroundColor: '#334155', fontSize: 10 } },
        formatter: function (params) {
          if (!params || !params.length) return '';
          const t = params[0].axisValue;
          return axisTooltip(params, '对齐后时间 = ' + fmt(t, 2) + ' s', units);
        }
      }),
      xAxis: axisType('对齐后时间 (s)', {
        nameLocation: 'middle', nameGap: 24, min: 0,
        axisLabel: { color: C.muted, fontSize: 11, formatter: function (v) { return fmt(v, 0); } }
      }),
      yAxis: [
        axisType('应力 (MPa)', {
          nameLocation: 'middle', nameGap: 46, min: 0, axisLine: { show: true, lineStyle: { color: '#93b4f5' } },
          axisLabel: { color: C.muted, fontSize: 11 }
        }),
        axisType('压缩应变 (%)', {
          nameLocation: 'middle', nameGap: 44, min: 0, splitLine: { show: false },
          axisLine: { show: true, lineStyle: { color: '#f2a3a3' } }, axisLabel: { color: C.muted, fontSize: 11 }
        })
      ],
      dataZoom: zoomConfig({ grid: { top: 48, bottom: 64 }, y: [0, 1], xBottom: 10, xHeight: 14 }),
      series: series
    };
  }

  function residualOption(sample) {
    if (!sample || !sample.curve) return emptyOption('请选择一个样品');
    const c = sample.curve;
    const n = Math.min(c.time_s.length, c.strain_comp_raw_pct.length, c.stress_raw_mpa.length);
    const strainRes = [];
    const stressRes = [];
    for (let i = 0; i < n; i++) {
      const t = num(c.time_s[i]);
      const er = num(c.strain_comp_raw_pct[i]);
      const es = num(c.strain_comp_pct[i]);
      const sr = num(c.stress_raw_mpa[i]);
      const ss = num(c.stress_mpa[i]);
      if (t !== null && er !== null && es !== null) strainRes.push([t, +(er - es).toFixed(5)]);
      if (t !== null && sr !== null && ss !== null) stressRes.push([t, +(sr - ss).toFixed(3)]);
    }
    const units = { '应变残差': '%', '应力残差': 'MPa' };
    return {
      animation: false,
      legend: legendBase({ top: 0, right: 60, left: 4, textStyle: { color: C.text, fontSize: 11 } }),
      grid: { left: 60, right: 104, top: 34, bottom: 56 },
      tooltip: tooltipBase({
        trigger: 'axis', axisPointer: { type: 'cross', label: { backgroundColor: '#334155', fontSize: 10 } },
        formatter: function (params) {
          if (!params || !params.length) return '';
          return axisTooltip(params, '时间 = ' + fmt(params[0].axisValue, 2) + ' s', units);
        }
      }),
      xAxis: axisType('', { min: 0, splitLine: { show: false }, axisLabel: { color: C.muted, fontSize: 10.5, formatter: function (v) { return fmt(v, 0); } } }),
      yAxis: [
        axisType('应变残差 (%)', { nameLocation: 'middle', nameGap: 40, axisLabel: { color: C.muted, fontSize: 10.5 }, splitLine: { lineStyle: { color: C.grid, type: 'dashed' } } }),
        axisType('应力残差 (MPa)', { nameLocation: 'middle', nameGap: 40, splitLine: { show: false }, axisLabel: { color: C.muted, fontSize: 10.5 } })
      ],
      dataZoom: zoomConfig({ grid: { top: 34, bottom: 56 }, y: [0, 1], xBottom: 8, xHeight: 14 }),
      series: [
        {
          name: '应变残差', type: 'line', showSymbol: false, yAxisIndex: 0, data: strainRes,
          lineStyle: { width: 1.0, color: '#dc2626' }, itemStyle: { color: '#dc2626' },
          areaStyle: { color: 'rgba(220, 38, 38, 0.08)' }, animation: false
        },
        {
          name: '应力残差', type: 'line', showSymbol: false, yAxisIndex: 1, data: stressRes,
          lineStyle: { width: 0.9, color: '#64748b', opacity: 0.7 }, itemStyle: { color: '#64748b' }, animation: false
        }
      ]
    };
  }

  /* ------------------------------------------------------------------------
   * 4) group statistics bar chart with error bars
   * ---------------------------------------------------------------------- */
  function statsOption(metric, groups) {
    if (!groups || !groups.length) return emptyOption('请在左侧勾选样品');
    const valid = groups.filter(function (g) { return g.n > 0; });
    if (!valid.length) return emptyOption('没有有效的指标数据');
    const n = groups.length;
    const barData = [];
    const errData = [];
    const scatterData = [];
    groups.forEach(function (g, i) {
      if (g.n > 0 && g.mean != null) {
        barData.push({ value: [i, g.mean], itemStyle: { color: g.color, borderRadius: [6, 6, 0, 0] } });
        if (g.std != null && g.n > 1) errData.push([i, g.mean - g.std, g.mean + g.std]);
        const vals = g.values || [];
        vals.forEach(function (v, k) {
          const off = vals.length > 1 ? (-0.2 + 0.4 * k / (vals.length - 1)) : 0;
          scatterData.push({ value: [i + off, v], itemStyle: { color: '#0f172a', opacity: 0.55, borderColor: '#fff', borderWidth: 1 } });
        });
      }
    });
    const digit = metric.digits === undefined ? 1 : metric.digits;
    return {
      animationDuration: 320,
      grid: { left: 66, right: 66, top: 42, bottom: 60 },
      dataZoom: zoomConfig({ grid: { top: 42, bottom: 60 }, y: [0], xBottom: 10, xHeight: 14 }),
      tooltip: tooltipBase({
        trigger: 'item',
        formatter: function (p) {
          if (p.seriesType === 'bar') {
            const g = groups[p.dataIndex];
            return '<b>' + g.name + '</b><br/>均值: ' + fmt(g.mean, digit) + ' ' + metric.unit + (g.std != null ? '<br/>标准差: ' + fmt(g.std, digit) + ' ' + metric.unit : '') + '<br/>n = ' + g.n;
          }
          if (p.seriesType === 'scatter') return '样品值: <b>' + fmt(p.value[1], digit) + ' ' + metric.unit + '</b>';
          return g_name(p.value[0]) + ' 均值 ± 标准差';
          function g_name(i) { const g = groups[Math.round(i)]; return g ? g.name : ''; }
        }
      }),
      xAxis: axisType('', {
        type: 'value', min: -0.55, max: n - 0.45, interval: 1, splitLine: { show: false },
        axisLabel: {
          color: C.text, fontSize: 12, fontWeight: 600,
          formatter: function (v) { const g = groups[Math.round(v)]; return g ? g.name : ''; }
        },
        axisTick: { show: false }
      }),
      yAxis: axisType(metric.label + (metric.unit ? ' (' + metric.unit + ')' : ''), {
        nameLocation: 'middle', nameGap: 48, min: 0,
        axisLabel: { color: C.muted, fontSize: 11 }
      }),
      series: [
        {
          name: metric.label, type: 'bar', data: barData, barWidth: 46, z: 2,
          label: {
            show: true, position: 'top', distance: 8, color: C.text, fontSize: 11, fontWeight: 700,
            formatter: function (p) { return fmt(p.value[1], digit); }
          },
          emphasis: { itemStyle: { opacity: 0.88 } }
        },
        {
          name: '均值 ± 标准差', type: 'custom', data: errData, z: 5, silent: true,
          renderItem: function (params, api) {
            const x = api.value(0);
            const low = api.coord([x, api.value(1)]);
            const high = api.coord([x, api.value(2)]);
            const half = 7;
            const style = { stroke: '#334155', lineWidth: 1.4, fill: null };
            return {
              type: 'group', children: [
                { type: 'line', shape: { x1: high[0] - half, y1: high[1], x2: high[0] + half, y2: high[1] }, style: style },
                { type: 'line', shape: { x1: low[0], y1: low[1], x2: high[0], y2: high[1] }, style: style },
                { type: 'line', shape: { x1: low[0] - half, y1: low[1], x2: low[0] + half, y2: low[1] }, style: style }
              ]
            };
          }
        },
        {
          name: '样品值', type: 'scatter', data: scatterData, symbolSize: 8, z: 6, itemStyle: { borderColor: '#fff', borderWidth: 1 },
          emphasis: { scale: 1.35 }
        }
      ]
    };
  }

  /* ------------------------------------------------------------------------
   * 5) strain–time smoothing view (single sample)
   * ---------------------------------------------------------------------- */
  function strainTimeOption(sample, opts, axis) {
    if (!sample || !sample.curve) return emptyOption('请选择一个样品');
    const c = sample.curve;
    const o = opts || {};
    const gColor = groupColor(sample.group);
    const showRes = !!o.showResidual;
    const units = {};
    const series = [];
    if (o.showRaw) {
      series.push({
        name: '原始应变（融合）', type: 'line', showSymbol: false, z: 2, connectNulls: false,
        data: pairs(c.time_s, c.strain_comp_raw_pct),
        lineStyle: { width: 1.1, color: '#94a3b8', type: 'dashed', opacity: 0.9 },
        itemStyle: { color: '#94a3b8' }, emphasis: { disabled: true }, animation: false
      });
      units['原始应变（融合）'] = '%';
    }
    if (o.showGauges) {
      (c.gauges || []).forEach(function (g, i) {
        const sname = (g.name || ('标距' + (i + 1))) + (g.included ? '' : '（不完整）');
        const col = GAUGE_COLORS[i % GAUGE_COLORS.length];
        series.push({
          name: sname, type: 'line', showSymbol: false, z: 1, connectNulls: false,
          data: pairs(c.time_s, g.strain_comp_pct),
          lineStyle: { width: 1.3, color: col, opacity: 0.72 }, itemStyle: { color: col },
          emphasis: { disabled: true }, animation: false
        });
        units[sname] = '%';
      });
    }
    series.push({
      name: '平滑应变', type: 'line', showSymbol: false, z: 5, connectNulls: false,
      data: pairs(c.time_s, c.strain_comp_pct),
      lineStyle: { width: 2.6, color: gColor }, itemStyle: { color: gColor },
      emphasis: { focus: 'series' }, animationDuration: 320
    });
    units['平滑应变'] = '%';
    if (showRes) {
      const n = Math.min(c.time_s.length, c.strain_comp_raw_pct.length, c.strain_comp_pct.length);
      const res = [];
      for (let i = 0; i < n; i++) {
        const t = num(c.time_s[i]);
        const r = num(c.strain_comp_raw_pct[i]);
        const s = num(c.strain_comp_pct[i]);
        if (t !== null && r !== null && s !== null) res.push([t, +(r - s).toFixed(5)]);
      }
      series.push({
        name: '残差（原始−平滑）', type: 'line', showSymbol: false, yAxisIndex: 1, z: 3, connectNulls: false,
        data: res, lineStyle: { width: 1.0, color: '#f59e0b' }, itemStyle: { color: '#f59e0b' },
        areaStyle: { color: 'rgba(245, 158, 11, 0.10)' }, emphasis: { disabled: true }, animation: false
      });
      units['残差（原始−平滑）'] = '%';
    }
    const xName = '对齐后时间 (s)';
    const yName = '压缩应变 (%)';
    const ax = axis || {};
    const xAxisOpt = axisType(xName, {
      nameLocation: 'middle', nameGap: 24, min: 0,
      axisLabel: { color: C.muted, fontSize: 10.5, formatter: function (v) { return fmt(v, 0); } }
    });
    const yBase = axisType(yName, {
      nameLocation: 'middle', nameGap: 42,
      min: function (v) { return Math.min(0, Math.floor((v.min || 0) * 10) / 10); },
      axisLabel: { color: C.muted, fontSize: 10.5 }
    });
    applyRange(xAxisOpt, ax.tMin, ax.tMax);
    applyRange(yBase, ax.eMin, ax.eMax);
    return {
      animationDuration: 300, animationDurationUpdate: 200,
      legend: legendBase({ data: series.map(function (s) { return s.name; }), right: 70 }),
      toolbox: toolbox(),
      grid: { left: 62, right: showRes ? 106 : 64, top: 46, bottom: 64 },
      tooltip: tooltipBase({
        trigger: 'axis', axisPointer: { type: 'cross', label: { backgroundColor: '#334155', fontSize: 10 } },
        formatter: function (params) {
          if (!params || !params.length) return '';
          const t = params[0].axisValue;
          return axisTooltip(params, '对齐后时间 = ' + fmt(t, 2) + ' s', units);
        }
      }),
      xAxis: xAxisOpt,
      yAxis: showRes ? [yBase, axisType('残差 (%)', {
        nameLocation: 'middle', nameGap: 36, splitLine: { show: false },
        axisLine: { show: true, lineStyle: { color: '#f59e0b' } },
        axisLabel: { color: C.muted, fontSize: 10.5 }
      })] : yBase,
      dataZoom: zoomConfig({ grid: { top: 46, bottom: 64 }, y: showRes ? [0, 1] : [0], xBottom: 10, xHeight: 14 }),
      series: series
    };
  }


  /* ------------------------------------------------------------------------
   * 6) start-matching chart: raw stress + currently aligned raw strain,
   *    with detected load-start / strain-start markers
   * ---------------------------------------------------------------------- */
  function startMatchOption(sample) {
    if (!sample || !sample.curve) return emptyOption('请选择一个样品');
    const c = sample.curve;
    const an = (sample.strain && sample.strain.anchors) || {};
    const units = {};
    const stressName = '原始应力';
    const strainName = '原始应变（当前对齐）';
    const stressSeries = {
      name: stressName, type: 'line', yAxisIndex: 0, showSymbol: false, z: 3,
      data: pairs(c.time_s, c.stress_raw_mpa),
      lineStyle: { width: 1.8, color: '#2563eb' }, itemStyle: { color: '#2563eb' },
      emphasis: { focus: 'series' }, animation: false
    };
    units[stressName] = 'MPa';
    const strainSeries = {
      name: strainName, type: 'line', yAxisIndex: 1, showSymbol: false, z: 3,
      data: pairs(c.time_s, c.strain_comp_raw_pct),
      lineStyle: { width: 1.6, color: '#dc2626' }, itemStyle: { color: '#dc2626' },
      emphasis: { focus: 'series' }, animation: false
    };
    units[strainName] = '%';
    if (Number.isFinite(Number(an.stress_start_s))) {
      stressSeries.markLine = {
        silent: true, symbol: 'none',
        lineStyle: { color: '#2563eb', type: 'dashed', width: 1.2 },
        label: { show: true, position: 'insideEndTop', color: '#2563eb', fontSize: 10, formatter: '应力起点' },
        data: [{ xAxis: Number(an.stress_start_s) }]
      };
    }
    const strainMarks = [];
    if (Number.isFinite(Number(an.mapped_onset_s))) {
      strainMarks.push({
        xAxis: Number(an.mapped_onset_s),
        lineStyle: { color: '#d97706', type: 'dashed', width: 1.2 },
        label: { show: true, position: 'insideEndBottom', color: '#b45309', fontSize: 10, formatter: '应变起点' }
      });
    }
    if (Number.isFinite(Number(an.mapped_strain_jump_s))) {
      strainMarks.push({
        xAxis: Number(an.mapped_strain_jump_s),
        lineStyle: { color: '#7c3aed', type: 'dotted', width: 1.1 },
        label: { show: true, position: 'insideMiddleBottom', color: '#6d28d9', fontSize: 9.5, formatter: '导数起点' }
      });
    }
    if (strainMarks.length) {
      strainSeries.markLine = {
        silent: true, symbol: 'none',
        label: { show: true, fontSize: 10 },
        data: strainMarks
      };
    }
    const series = [stressSeries, strainSeries];
    const tl = c.time_s || [];
    const T = tl.length ? Math.max(0, Number(tl[tl.length - 1]) || 0) : 0;
    const focusVals = [an.stress_start_s, an.mapped_onset_s, an.mapped_strain_jump_s]
      .map(Number)
      .filter(function (v) { return Number.isFinite(v) && v >= -2 && v <= T; });
    let focusEnd = Math.max(20, focusVals.reduce(function (m, v) { return Math.max(m, v + 10); }, 0));
    if (T > 0) focusEnd = Math.min(T, Math.max(10, focusEnd));
    const xAxisOpt = axisType('当前对齐时间 (s)', {
      nameLocation: 'middle', nameGap: 24, min: 0, max: T > 0 ? T : undefined,
      axisLabel: { color: C.muted, fontSize: 10.5, formatter: function (v) { return fmt(v, 1); } }
    });
    const yStress = axisType('应力 (MPa)', {
      nameLocation: 'middle', nameGap: 44, min: 0,
      axisLine: { show: true, lineStyle: { color: '#93b4f5' } },
      axisLabel: { color: C.muted, fontSize: 10.5 }
    });
    const yStrain = axisType('应变 (%)', {
      nameLocation: 'middle', nameGap: 42, min: 0, splitLine: { show: false },
      axisLine: { show: true, lineStyle: { color: '#f2a3a3' } },
      axisLabel: { color: C.muted, fontSize: 10.5 }
    });
    return {
      animationDuration: 250, animationDurationUpdate: 150,
      legend: legendBase({ data: series.map(function (s) { return s.name; }), right: 70 }),
      toolbox: toolbox(),
      grid: { left: 64, right: 106, top: 46, bottom: 64 },
      tooltip: tooltipBase({
        trigger: 'axis', axisPointer: { type: 'cross', label: { backgroundColor: '#334155', fontSize: 10 } },
        formatter: function (params) {
          if (!params || !params.length) return '';
          return axisTooltip(params, '当前对齐时间 = ' + fmt(params[0].axisValue, 2) + ' s', units);
        }
      }),
      xAxis: xAxisOpt,
      yAxis: [yStress, yStrain],
      dataZoom: zoomConfig({
        grid: { top: 46, bottom: 64 }, y: [0, 1], xBottom: 10, xHeight: 14,
        xStartValue: 0, xEndValue: focusEnd > 0 ? focusEnd : undefined
      }),
      series: series
    };
  }

  global.SSCharts = {
    GROUP_COLORS: GROUP_COLORS,
    GAUGE_COLORS: GAUGE_COLORS,
    groupColor: groupColor,
    fmt: fmt,
    num: num,
    pairs: pairs,
    singleOption: singleOption,
    strainTimeOption: strainTimeOption,
    startMatchOption: startMatchOption,
    compareOption: compareOption,
    processOption: processOption,
    residualOption: residualOption,
    statsOption: statsOption,
    emptyOption: emptyOption
  };
})(window);
