const $ = id => document.getElementById(id);
async function load() {
  const s = await (await fetch('/api/board')).json();
  $('title').textContent = s.title;
  $('now').textContent = new Date(s.now * 1000).toLocaleTimeString('ru', {hour: '2-digit', minute: '2-digit'});
  $('cars').replaceChildren(...s.cars.map(c => {
    const tr = document.createElement('tr');
    for (const text of [c.plate, c.stage]) tr.append(Object.assign(document.createElement('td'), {textContent: text}));
    return tr;
  }));
}
const tick = () => load().catch(() => { $('now').textContent = 'Нет связи'; }).finally(() => setTimeout(tick, 3000));
tick();
