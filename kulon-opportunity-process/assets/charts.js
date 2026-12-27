(function () {
  var style = getComputedStyle(document.documentElement);
  var accent = style.getPropertyValue('--accent').trim();
  var accent2 = style.getPropertyValue('--accent2').trim();
  var ink = style.getPropertyValue('--ink').trim();
  var muted = style.getPropertyValue('--muted').trim();
  var rule = style.getPropertyValue('--rule').trim();
  var bg2 = style.getPropertyValue('--bg2').trim();
  var font = "'Instrument Sans','Microsoft YaHei','PingFang SC',sans-serif";

  // --- Chart: 各阶段建议标准停留时长 ---
  var stageEl = document.getElementById('chart-stage-days');
  if (stageEl) {
    var stageChart = echarts.init(stageEl, null, { renderer: 'svg' });
    stageChart.setOption({
      animation: false,
      textStyle: { fontFamily: font },
      grid: { left: 96, right: 48, top: 16, bottom: 28 },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        appendToBody: true,
        formatter: function (p) {
          return p[0].name + '<br/>建议停留上限：<b>' + p[0].value + ' 天</b>';
        }
      },
      xAxis: {
        type: 'value',
        max: 18,
        axisLabel: { color: muted, fontSize: 11, formatter: '{value} 天' },
        axisLine: { show: false },
        axisTick: { show: false },
        splitLine: { lineStyle: { color: rule, type: 'dashed' } }
      },
      yAxis: {
        type: 'category',
        inverse: true,
        data: ['需求讨论', '售前询价', '方案确定', '报价与交期', '商务推进'],
        axisLabel: { color: ink, fontSize: 12 },
        axisLine: { lineStyle: { color: rule } },
        axisTick: { show: false }
      },
      series: [{
        type: 'bar',
        data: [7, 5, 10, 7, 15],
        barWidth: 18,
        itemStyle: { color: accent, borderRadius: [0, 2, 2, 0] },
        label: {
          show: true,
          position: 'right',
          color: accent2,
          fontWeight: 700,
          fontSize: 12,
          formatter: '{c}'
        }
      }]
    });
    window.addEventListener('resize', function () { stageChart.resize(); });
  }

  // --- Chart: AI 沟通质量评分构成 ---
  var aiEl = document.getElementById('chart-ai-weight');
  if (aiEl) {
    var aiChart = echarts.init(aiEl, null, { renderer: 'svg' });
    aiChart.setOption({
      animation: false,
      textStyle: { fontFamily: font },
      color: [accent, accent2, accent + 'B3', accent2 + 'B3'],
      tooltip: {
        trigger: 'item',
        appendToBody: true,
        formatter: '{b}<br/>权重：<b>{c}%</b>'
      },
      legend: {
        orient: 'vertical',
        right: '8%',
        top: 'center',
        itemWidth: 10,
        itemHeight: 10,
        itemGap: 16,
        textStyle: { color: ink, fontSize: 12.5 }
      },
      series: [{
        type: 'pie',
        radius: ['48%', '70%'],
        center: ['34%', '50%'],
        avoidLabelOverlap: true,
        itemStyle: { borderColor: bg2, borderWidth: 3 },
        label: {
          show: true,
          formatter: '{d}%',
          color: ink,
          fontSize: 12,
          fontWeight: 700
        },
        labelLine: { length: 10, length2: 12, lineStyle: { color: rule } },
        data: [
          { value: 30, name: '沟通频次' },
          { value: 20, name: '客户友好度' },
          { value: 25, name: '专业性' },
          { value: 25, name: '客户反馈' }
        ]
      }],
      graphic: [{
        type: 'text',
        left: '27%',
        top: '46%',
        style: {
          text: '100 分',
          fontFamily: font,
          fontSize: 22,
          fontWeight: 700,
          fill: accent
        }
      }, {
        type: 'text',
        left: '28.5%',
        top: '54%',
        style: {
          text: '综合评分',
          fontFamily: font,
          fontSize: 11,
          fill: muted
        }
      }]
    });
    window.addEventListener('resize', function () { aiChart.resize(); });
  }
})();
