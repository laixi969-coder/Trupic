// Resolve the compact display list against this workspace's enabled scenarios.
function creationDock(home) {
  const all = home.scenarios || [];
  if (!home.creationDock) return all;
  return home.creationDock.map(action => {
    const sc = all.find(x => x.id === action.id) || {};
    return {
      ...sc, shortLabel: action.label, ...action,
      picks: [...(action.tools || []), ...(sc.picks || []).filter(p => p.label !== '今日待办')],
    };
  });
}

function stage(prompt, text) {
  return prompt + (text || '').replace(/^(做一张海报|做一条短视频|图解科普|写一条朋友圈文案)，/, '');
}

module.exports = { creationDock, stage };
