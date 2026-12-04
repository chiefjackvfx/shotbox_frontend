function installWindowMenu(url, token, supportsThrough) {
  if (location.href !== url || window !== top) return;
  const menu = document.querySelector('#webDrop');
  const board = document.querySelector('#board');
  const header = document.querySelector('body > header');
  const controls = header?.querySelector('#windowControls');
  const title = header?.querySelector('#boardTitle');
  if (!menu || !board || !controls || !title) return;

  const visibility = header.querySelector('#barVisibility');
  if (visibility) {
    header.classList.add('bar-fixed');
    visibility.setAttribute('aria-pressed','true');
    visibility.title='Auto-hide menu bar';
  }

  const style = document.createElement('style');
  style.textContent = `html.board-glass, html.board-glass body, html.board-glass #board {background:transparent}
    html.board-through body > header {inset:0 0 auto}
    #windowControls button {width:30px; height:26px; padding:0; background:transparent; border:0; font:16px/1 system-ui}
    #windowControls button:hover, #windowControls button[aria-pressed=true] {background:#443732;color:#ffba99}
    .board-mode-controls {display:flex;align-items:center;gap:3px}
    #windowControls .top-toggle {width:auto}
    #windowControls .top-toggle, .board-mode-controls button {height:26px;padding:0 7px;white-space:nowrap;font:12px/1 system-ui}
    .board-mode-controls button[aria-pressed=true] {background:#443732;color:#ffba99}
    #webDrop > .window-option {display:none}
    .board-popup .window-option[aria-checked=true]::after {content:'✓'}
    #boardTitle {cursor:move}`;
  document.head.append(style);
  const selector = document.getElementById('canvas-selector');
  if (selector) {
    const picker = document.createElement('details');
    picker.className = 'popout-board-picker';
    const summary = document.createElement('summary');
    summary.textContent = 'Boards';
    picker.append(summary, selector);
    header.insertBefore(picker, controls);
    style.textContent += `
      .popout-board-picker {position:relative;flex:none}
      .popout-board-picker summary {cursor:pointer;padding:4px 8px}
      html.native-board body:has(#canvas-selector) .popout-board-picker[open] #canvas-selector {
        display:flex;flex-direction:column;align-items:stretch;position:absolute;
        inset:100% 0 auto auto;width:max-content;max-width:80vw;
        height:auto;max-height:60vh;overflow:auto;padding:6px}
    `;
    document.addEventListener('pointerdown', event => {
      if (!picker.contains(event.target)) picker.open = false;
    });
    picker.addEventListener('keydown', event => {
      if (event.key === 'Escape') { picker.open = false; summary.focus(); }
    });
  }
  const send = (event,key) => {
    if (event.isTrusted && location.href === url) prompt(token,key);
  };
  const options = [];
  function button(parent,key,label,text=label) {
    const b = document.createElement('button');
    b.type='button'; b.title=label; b.setAttribute('aria-label',label); b.textContent=text;
    if (parent === menu) {
      b.className='window-option'; b.setAttribute('role','menuitemcheckbox');
    }
    b.onclick = event => {
      send(event,key);
      if (parent === menu || event.detail > 0) board.focus({preventScroll:true});
    };
    parent.append(b);
    if (['glass','top','through'].includes(key)) options.push([b,key,parent===menu?'aria-checked':'aria-pressed']);
    return b;
  }
  button(menu,'top','Always on top');
  button(menu,'glass','Transparent background');
  const menuMax = button(menu,'maximize','Maximize');
  for (const b of [menuMax, button(menu,'minimize','Minimize')]) {
    b.dataset.section='window'; b.setAttribute('role','menuitem');
  }
  const modes = document.createElement('div');
  modes.className='board-mode-controls';
  modes.setAttribute('role','group');
  modes.setAttribute('aria-label','Canvas modes');
  header.insertBefore(modes, header.querySelector('#barVisibility') || controls);
  button(modes,'glass','Transparent background','Transparent BG');
  if (supportsThrough) {
    button(menu,'through','Click-through');
    button(modes,'through','Click-through');
    // Use the revealed height, not bottom: the hover strip rests off-screen.
    const report = () => prompt(token,'header:'+Math.ceil(header.getBoundingClientRect().height*devicePixelRatio));
    new ResizeObserver(report).observe(header); window.addEventListener('resize',report);
  }
  button(controls,'top','Always on top').className='top-toggle';
  button(controls,'minimize','Minimize','−');
  const max = button(controls,'maximize','Maximize','□');
  button(controls,'close','Close','×');
  title.addEventListener('pointerdown',e => {
    if (e.isPrimary && e.button===0) { e.preventDefault(); send(e,'move'); }
  });
  // Catch only the outside four pixels. No overlay intercepts board gestures
  // or occludes the header's CSS hover target.
  const edgeAt = e => {
    if (document.documentElement.matches('.board-maximized,.board-through') || document.querySelector('dialog[open]')) return '';
    return (e.clientY < 4 ? 'n' : e.clientY >= innerHeight-4 ? 's' : '') +
           (e.clientX < 4 ? 'w' : e.clientX >= innerWidth-4 ? 'e' : '');
  };
  window.addEventListener('pointermove', e => {
    const dir=edgeAt(e);
    if (dir) document.documentElement.style.setProperty('--native-edge',dir+'-resize');
    document.documentElement.classList.toggle('native-edge',Boolean(dir));
  },true);
  style.textContent += 'html.native-edge,html.native-edge * {cursor:var(--native-edge)!important}';
  window.addEventListener('pointerdown', e => {
    const dir=edgeAt(e);
    if (!dir || !e.isPrimary || e.button !== 0) return;
    e.preventDefault(); e.stopImmediatePropagation(); send(e,'resize:'+dir);
  },true);
  globalThis.updateWindowMenu = state => {
    const html=document.documentElement;
    html.classList.toggle('board-glass',state.glass);
    html.classList.toggle('board-through',state.through);
    html.classList.toggle('board-maximized',state.maximized);
    max.title=state.maximized?'Restore':'Maximize'; max.setAttribute('aria-label',max.title);
    menuMax.title=menuMax.textContent=max.title; menuMax.setAttribute('aria-label',max.title);
    max.textContent=state.maximized?'❐':'□';
    for (const [b,key,attr] of options) b.setAttribute(attr,String(state[key]));
  };
}
