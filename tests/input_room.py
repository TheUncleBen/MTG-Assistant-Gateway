INPUT_ROOM = """((e) => { const s = getComputedStyle(e);
  return ['borderLeftWidth', 'borderRightWidth', 'paddingLeft', 'paddingRight']
    .reduce((room, side) => room - parseFloat(s[side]), e.getBoundingClientRect().width); })"""
