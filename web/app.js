const $ = id => document.getElementById(id);
const time = ts => ts ? new Date(ts * 1000).toLocaleTimeString('ru', {hour: '2-digit', minute: '2-digit'}) : '';
const date = ts => new Date(ts * 1000).toLocaleDateString('ru', {day: '2-digit', month: '2-digit'});
const el = (tag, text = '', cls = '') => Object.assign(document.createElement(tag), {textContent: text, className: cls});
const car = v => [v.color, v.make, v.model].filter(Boolean).join(' ');
const label = v => v.plate || `Без номера, визит ${v.id}`;
let last = '', editing = 0;

function button(text, run, cls = '') {
  const b = el('button', text, cls);
  b.onclick = run;
  return b;
}
async function post(id, action, body = {}) {
  const r = await fetch(`/api/visits/${id}/${action}`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const data = await r.json();
  if (!r.ok) throw new Error(data.error);
  await load();
}
const act = (...args) => post(...args).catch(e => alert(e.message));

function edit(v) {
  const form = $('form'), p = v.previous;
  editing = v.id;
  for (const i of form.querySelectorAll('input')) i.value = v[i.name] || '';
  if (p) for (const k of ['client', 'phone']) form.elements[k].value ||= p[k];
  $('hint').textContent = p ? `С этим номером уже приезжала машина: ${car(p) || 'без описания'}. Сверьте, та же ли она.` : '';
  $('error').textContent = '';
  $('card').showModal();
}
$('close').onclick = () => $('card').close();
$('form').onsubmit = async e => {
  e.preventDefault();
  try { await post(editing, 'confirm', Object.fromEntries(new FormData(e.target))); $('card').close(); }
  catch (err) { $('error').textContent = err.message; }
};

function plan(s) {
  const svg = (tag, attrs, text) => {
    const n = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    n.textContent = text || '';
    return n;
  };
  $('plan').replaceChildren(...s.places.flatMap(p => {
    const [x, y, w, h] = p.rect, v = s.visits.find(v => v.place === p.id);
    return [svg('rect', {x, y, width: w, height: h, class: v ? (v.status === 'new' ? 'new' : 'busy') : ''}),
      svg('text', {x: x + 1, y: y + 3}, p.name),
      ...(v ? [svg('text', {x: x + 1, y: y + h / 2 + 1, class: 'plate'}, v.plate || `Визит ${v.id}`),
               svg('text', {x: x + 1, y: y + h - 1.5}, `с ${time(v.moves.at(-1)?.arrived)}`)] : [])];
  }));
}

function render(s) {
  const name = id => s.places.find(p => p.id === id)?.name || 'Не на месте';
  plan(s);
  const fresh = s.visits.filter(v => v.status === 'new').map(v => {
    const box = el('div', '', 'item new'), row = el('div', '', 'row');
    row.append(button('Заполнить карточку', () => edit(v)),
      ...v.candidates.map(c => button(`Это ${label(c)}`, () => act(v.id, 'merge', {into: c.id}), 'plain')),
      button('Убрать', () => confirm('Убрать эту машину из списка?') && act(v.id, 'finish'), 'plain'));
    box.append(el('strong', label(v)), el('p', `${name(v.place)}, появилась в ${time(v.created)}`), row);
    return box;
  });
  $('new').replaceChildren(...(fresh.length ? fresh : [el('p', 'Новых машин нет.', 'soft')]));
  const busy = s.visits.filter(v => v.status === 'active').map(v => {
    const box = el('div', '', 'item'), row = el('div', '', 'row');
    row.append(button('Изменить', () => edit(v), 'plain'),
      button('Выдана клиенту', () => confirm(`Закрыть визит ${label(v)}?`) && act(v.id, 'finish'), 'plain'));
    box.append(el('strong', label(v)), el('p', [car(v), name(v.place), v.master && `мастер ${v.master}`].filter(Boolean).join(', ')), row);
    return box;
  });
  $('active').replaceChildren(...(busy.length ? busy : [el('p', 'Заполните карточку новой машины, и она появится здесь.', 'soft')]));
  $('trips').replaceChildren(...s.trips.map(t => {
    const tr = el('tr');
    tr.append(el('td', label({plate: t.plate, id: t.visit})), el('td', `${date(t.arrived)} ${time(t.arrived)}`),
      el('td', {here: 'на месте', moving: 'переезжает или выехала', gone: `${date(t.left)} ${time(t.left)}`}[t.where]),
      el('td', t.number === 1 ? 'первый' : `${t.number}-й, вернулась`));
    const route = el('td', '', 'route');
    route.append(...t.route.map(m => el('div', `${time(m.arrived)}–${time(m.left_at) || 'сейчас'} ${name(m.place)}${m.guessed ? ' (без номера, проверьте)' : ''}`)));
    tr.append(route);
    return tr;
  }));
  $('moves').replaceChildren(...s.moves.map(m => {
    const tr = el('tr');
    tr.append(el('td', label({plate: m.plate, id: m.visit_id})), el('td', name(m.place) + (m.guessed ? ' (без номера, проверьте)' : '')),
      el('td', time(m.arrived)), el('td', time(m.left_at) || 'стоит'));
    return tr;
  }));
  $('outbox').replaceChildren(...(s.outbox.length ? s.outbox.map(o => el('li', `${time(o.ts)} ${o.action} ${o.body}: ${o.result}`))
    : [el('li', 'Запросов ещё не было.', 'soft')]));
}

async function load() {
  const s = await (await fetch('/api/state')).json();
  $('title').textContent = s.title;
  $('demo').hidden = !s.demo;
  $('now').textContent = time(s.now);
  const key = JSON.stringify({...s, now: 0});
  if (key !== last) { last = key; render(s); }
}
const tick = () => load().catch(() => { $('now').textContent = 'Нет связи с программой'; }).finally(() => setTimeout(tick, 2000));
tick();
