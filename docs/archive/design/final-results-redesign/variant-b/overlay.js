(() => {
  function decorate() {
    document.querySelectorAll('.badge').forEach((badge) => {
      const text = badge.textContent.trim();
      badge.classList.toggle('prototype-approved', text === 'Aprobada para demo');
      badge.classList.toggle('prototype-rejected', text === 'Rechazada para demo');
      badge.classList.toggle('prototype-inconclusive', text === 'Positivo no concluyente');
      badge.classList.toggle('prototype-undocumented', text === 'Veredicto no documentado');
    });
    const nav = document.querySelector('#detail:not([hidden]) .section-nav');
    if (!nav || nav.previousElementSibling?.classList.contains('prototype-stages')) return;
    const headers = [...document.querySelectorAll('#recorrido .journey-entry > header')];
    if (!headers.length) return;
    const strip = document.createElement('div');
    strip.className = 'prototype-stages';
    headers.forEach((header) => {
      const title = header.querySelector('h3');
      const status = header.querySelector('p');
      if (!title || !status) return;
      const item = document.createElement('a');
      item.href = '#recorrido';
      const strong = document.createElement('strong');
      strong.textContent = title.textContent;
      const small = document.createElement('small');
      small.textContent = status.textContent;
      item.append(strong, small);
      strip.append(item);
    });
    nav.before(strip);
  }
  decorate();
  new MutationObserver(decorate).observe(document.querySelector('main') || document.body, { childList: true, subtree: true });
})();
