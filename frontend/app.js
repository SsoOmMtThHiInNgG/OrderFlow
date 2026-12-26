const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const money = n => new Intl.NumberFormat('ru-RU', {style:'currency', currency:'BYN'}).format(n || 0);
const date = s => new Date(s).toLocaleString('ru-RU');
let token = sessionStorage.getItem('token'), user = null, tab = '', products = [], warehouses = [], list = [], cart = {};

async function api(path, method = 'GET', body) {
  const r = await fetch('/api/' + path, {method, headers: {'Content-Type':'application/json', Authorization:'Bearer ' + token}, body: body && JSON.stringify(body)});
  const d = await r.json().catch(() => ({}));
  if (r.status === 401 && user) logout();
  if (!r.ok) throw Error(typeof d.detail === 'string' ? d.detail : 'Проверьте заполнение полей');
  return d;
}
function toast(t) { const e = $('#toast'); e.textContent = t; e.classList.add('show'); setTimeout(() => e.classList.remove('show'), 3200); }

// Поля форм: [имя, подпись, значение, атрибуты]
const fields = list => list.map(([n, label, value = '', attrs = 'required']) => `<label>${esc(label)}<input name="${n}" value="${esc(value)}" ${attrs}></label>`).join('');
function dialog(title, html, onSubmit, action = 'Сохранить') {
  $('#form').innerHTML = `<div class="dialog-head"><h2>${title}</h2><button type="button" class="x" data-a="close">×</button></div>${html}<button class="primary full">${action}</button>`;
  $('#form').onsubmit = async e => {
    e.preventDefault();
    try { await onSubmit(Object.fromEntries(new FormData(e.target))); $('#dialog').close(); await render(); }
    catch (err) { toast(err.message); }
  };
  $('#dialog').showModal();
}
const panel = (title, body, button = '') => `<div class="panel"><div class="panel-head"><h2>${title}</h2>${button}</div>${body}</div>`;
const btn = (a, id, text, cls = 'smallbtn') => `<button type="button" class="${cls}" data-a="${a}" data-id="${id}">${text}</button>`;
const table = (heads, rows, empty) => rows.length ? `<div class="table-wrap"><table><thead><tr>${heads.map(h => `<th>${h}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>` : `<p class="muted">${empty}</p>`;

// ---------- вход ----------
function showAuth(register = false) {
  $('#nav').innerHTML = $('#who').innerHTML = '';
  const extra = register ? fields([['name','ФИО'], ['phone','Телефон'], ['address','Адрес']]) : '';
  $('#main').innerHTML = `<div class="auth">${panel(register ? 'Регистрация' : 'Вход',
    `<form id="authForm">${fields([['login','Логин','','required minlength="3"'], ['password','Пароль','','required minlength="6" type="password"']])}${extra}
     <button class="primary">${register ? 'Зарегистрироваться' : 'Войти'}</button>
     <button type="button" class="ghost" id="switch">${register ? 'У меня есть аккаунт' : 'Создать аккаунт'}</button></form>`)}</div>`;
  $('#switch').onclick = () => showAuth(!register);
  $('#authForm').onsubmit = async e => {
    e.preventDefault();
    try {
      const d = await api('orders/auth/' + (register ? 'register' : 'login'), 'POST', Object.fromEntries(new FormData(e.target)));
      token = d.token; sessionStorage.setItem('token', token); start();
    } catch (err) { toast(err.message); }
  };
}
function logout() { sessionStorage.removeItem('token'); token = user = null; showAuth(); }
async function start() {
  if (!token) return showAuth();
  try { user = await api('orders/me'); } catch { return logout(); }
  cart = JSON.parse(localStorage.getItem('cart:' + user.login) || '{}');
  tab = user.role === 'admin' ? 'orders' : 'shop';
  render().catch(e => toast(e.message));
}

// ---------- экраны ----------
const TABS = {
  user: {shop:'Товары', orders:'Заказы', profile:'Профиль'},
  admin: {orders:'Заказы', stock:'Склады', delivery:'Доставка', analytics:'Аналитика', profile:'Профиль'}
};
const cartCount = () => Object.values(cart).reduce((a, b) => a + b, 0);
function saveCart() { localStorage.setItem('cart:' + user.login, JSON.stringify(cart)); }
async function loadCatalog() { [products, warehouses] = await Promise.all([api('catalog/products'), api('catalog/warehouses')]); }

const views = {
  async shop() {
    await loadCatalog();
    return panel('Все товары', `<div class="product-grid">${products.map(p => `<div class="product"><span class="stock">${p.stock ? 'В наличии: ' + p.stock : 'Нет в наличии'}</span><h3>${esc(p.name)}</h3><p>${esc(p.category)}. ${esc(p.description)}</p><strong>${money(p.price)}</strong>${p.stock ? btn('add', p.id, 'В корзину', 'primary') : ''}</div>`).join('')}</div>`,
      btn('cart', '', `Корзина (${cartCount()})`, 'primary'));
  },
  async orders() {
    const admin = user.role === 'admin';
    list = await api('orders/orders');
    const rows = list.map(o => {
      const open = ['Новый','Подтверждён','Комплектуется'].includes(o.status);
      const next = {'Новый':'Подтверждён', 'Подтверждён':'Комплектуется'}[o.status];
      const actions = [open && btn('executor', o.id, 'Исполнитель'), open && btn('items', o.id, 'Состав'),
        next && btn('next', o.id, next === 'Подтверждён' ? 'Подтвердить' : 'Комплектовать'), open && btn('ship', o.id, 'Отправить'),
        !['Доставлен','Отменён'].includes(o.status) && btn('cancel', o.id, 'Отменить', 'smallbtn danger')].filter(Boolean).join('');
      return `<tr><td><b>#${o.id.slice(-6).toUpperCase()}</b><br>${date(o.created_at)}<br>${esc(o.warehouse_name)}</td>
        <td>${esc(o.customer_name)}<br>${esc(o.customer_phone)}<br>${esc(o.address)}</td><td>${esc(o.executor)}</td>
        <td>${o.items.map(i => `${esc(i.name)} × ${i.quantity}`).join('<br>')}<br><b>${money(o.total)}</b></td>
        <td><span class="tag">${esc(o.status)}</span><details><summary>История</summary>${(o.history || []).map(h => `${date(h.at)}: ${esc(h.note || h.status)}`).join('<br>')}</details></td>
        ${admin ? `<td><div class="actions">${actions}</div></td>` : ''}</tr>`;
    });
    return panel(admin ? 'Заказы всех пользователей' : 'Мои заказы',
      table(['Заказ и склад','Клиент','Исполнитель','Состав','Статус', ...(admin ? ['Действия'] : [])], rows, 'Заказов пока нет'), btn('refresh', '', 'Обновить', 'ghost'));
  },
  async stock() {
    await loadCatalog();
    const rows = products.map(p => `<tr><td>${esc(p.name)}<br>${esc(p.sku)}</td><td>${money(p.price)}</td>
      <td>${warehouses.map(w => `${esc(w.name)}: ${p.stocks[w.id] || 0}`).join('<br>')}</td>
      <td><div class="actions">${btn('product', p.id, 'Изменить')}${btn('delProduct', p.id, 'Удалить', 'smallbtn danger')}</div></td></tr>`);
    return panel('Товары на складах', table(['Товар','Цена','Остатки',''], rows, 'Товаров нет'), btn('product', '', 'Добавить товар', 'primary')) +
      panel('Склады', warehouses.map(w => `<div class="row"><span><b>${esc(w.name)}</b><br>${esc(w.address)}</span>${btn('delWarehouse', w.id, 'Удалить', 'smallbtn danger')}</div>`).join(''), btn('warehouse', '', 'Создать склад', 'primary'));
  },
  async delivery() {
    list = await api('orders/shipments');
    const rows = list.map(s => `<tr><td>#${s.order_id.slice(-6).toUpperCase()}</td><td>${esc(s.executor)}</td><td>${esc(s.destination)}</td><td>${esc(s.current_location)}</td>
      <td><span class="tag">${esc(s.status)}</span><details><summary>История</summary>${s.history.map(h => `${date(h.at)}: ${esc(h.status)}, ${esc(h.location)} ${esc(h.note)}`).join('<br>')}</details></td>
      <td>${['Доставлено','Отменено'].includes(s.status) ? '' : btn('track', s.id, 'Обновить')}</td></tr>`);
    return panel('Доставка', table(['Заказ','Исполнитель','Куда','Где сейчас','Статус',''], rows, 'Отправлений нет. Отправьте заказ на вкладке «Заказы».'));
  },
  async analytics() {
    const [s, m, events] = await Promise.all(['summary','metrics','events'].map(x => api('analytics/' + x)));
    const d = m.delivery_efficiency || {};
    const stats = items => `<div class="stats">${items.map(([k, v]) => `<article><small>${k}</small><b>${v}</b></article>`).join('')}</div>`;
    const bars = (data = [], key, value) => { const max = Math.max(1, ...data.map(x => +x[value])); return `<div class="bars">${data.map(x => `<div class="bar"><span>${esc(x[key])}</span><div><i style="display:block;width:${100 * x[value] / max}%"></i></div><b>${+x[value]}</b></div>`).join('') || 'Нет данных'}</div>`; };
    return stats([['Заказов', +s.orders || 0], ['Выручка без отмен', money(s.revenue)], ['Доставлено заказов', +s.delivered || 0]]) +
      stats([['Среднее время выполнения, ч', m.average_completion_hours?.hours ?? '—'], ['Активные доставки', +d.active_shipments || 0], ['Проблемы доставки', +d.delivery_problems || 0]]) +
      panel('Динамика заказов', bars(m.orders_by_day, 'day', 'orders'), btn('refresh', '', 'Обновить', 'ghost')) +
      panel('Популярность товаров', bars(m.popular_products, 'product', 'quantity')) +
      panel('Последние события', `<div class="events">${events.map(e => `<div class="event"><span>${esc(e.event_type)}, заказ ${esc(e.order_id.slice(-6))}, ${esc(e.customer_name)}</span><span>${esc(e.status)} ${esc(e.event_time)}</span></div>`).join('') || 'Событий нет'}</div>`);
  },
  async profile() {
    user = await api('orders/me');
    const info = [['ФИО', user.name], ['Телефон', user.phone]];
    if (user.role === 'user') info.push(['Адрес', user.address], ['Карта оплаты', user.card ? `•••• ${user.card.last4}, до ${user.card.expiry}` : 'не добавлена']);
    return panel('Профиль', info.map(([k, v]) => `<div class="row"><span>${k}</span><b>${esc(v || '—')}</b></div>`).join(''), btn('profile', '', 'Изменить', 'primary'));
  }
};

async function render() {
  $('#nav').innerHTML = Object.entries(TABS[user.role]).map(([k, v]) => `<button class="nav ${k === tab ? 'active' : ''}" data-a="tab" data-id="${k}">${v}</button>`).join('');
  $('#who').innerHTML = `<span>${esc(user.name)}</span>${btn('logout', '', 'Выйти')}`;
  const wanted = tab, html = await views[wanted]();
  if (user && wanted === tab) $('#main').innerHTML = html;
}

// ---------- действия ----------
function cartDialog() {
  const lines = Object.entries(cart).map(([id, q]) => ({p: products.find(x => x.id === id), id, q})).filter(x => x.p);
  if (!lines.length) return toast('Корзина пуста');
  const total = lines.reduce((s, x) => s + x.p.price * x.q, 0);
  dialog('Корзина', lines.map(x => `<div class="row"><span>${esc(x.p.name)}<br>${money(x.p.price)}</span><input type="number" name="${x.id}" min="0" max="${x.p.stock}" value="${x.q}" aria-label="Количество"></div>`).join('') +
    `<p>Сумма: <b>${money(total)}</b>. Чтобы убрать товар, поставьте 0.</p>`, async values => {
      cart = Object.fromEntries(Object.entries(values).map(([k, v]) => [k, +v]).filter(([, v]) => v > 0)); saveCart();
      if (cartCount()) setTimeout(payDialog);
    }, 'Перейти к оплате');
}
function payDialog() {
  const items = Object.entries(cart).map(([product_id, quantity]) => ({product_id, quantity}));
  const total = items.reduce((s, i) => s + (products.find(p => p.id === i.product_id)?.price || 0) * i.quantity, 0);
  if (!user.card) { tab = 'profile'; render(); return toast('Добавьте карту в профиле, корзина сохранится'); }
  dialog('Оплата', `<p>Карта •••• ${esc(user.card.last4)}<br>Доставка: ${esc(user.address)}<br>К оплате: <b>${money(total)}</b></p><p class="muted">Учебная оплата: деньги не списываются.</p>`, async () => {
    const made = await api('orders/checkout', 'POST', items);
    cart = {}; saveCart(); tab = 'orders';
    toast(`Оплачено. Создано заказов: ${made.length}`);
  }, 'Оплатить');
}

const actions = {
  tab: id => { tab = id; }, refresh: () => {}, logout,
  close: () => $('#dialog').close(),
  add(id) { const p = products.find(x => x.id === id); if ((cart[id] || 0) >= p.stock) return toast('Больше нет на складах'); cart[id] = (cart[id] || 0) + 1; saveCart(); toast('Добавлено в корзину'); },
  cart: cartDialog,
  next: id => api(`orders/orders/${id}/status?status=${encodeURIComponent(list.find(o => o.id === id).status === 'Новый' ? 'Подтверждён' : 'Комплектуется')}`, 'PATCH'),
  cancel: id => confirm('Отменить заказ?') && api(`orders/orders/${id}/status?status=${encodeURIComponent('Отменён')}`, 'PATCH'),
  ship: id => api(`orders/orders/${id}/ship`, 'POST'),
  executor: id => dialog('Исполнитель', fields([['executor', 'ФИО исполнителя']]), v => api(`orders/orders/${id}/executor?executor=${encodeURIComponent(v.executor)}`, 'PATCH')),
  async items(id) {
    await loadCatalog();
    const o = list.find(x => x.id === id), old = Object.fromEntries(o.items.map(i => [i.product_id, i.quantity]));
    const rows = products.filter(p => old[p.id] || p.stocks[o.warehouse_id] > 0).map(p => `<div class="row"><span>${esc(p.name)}<br>свободно на складе: ${p.stocks[o.warehouse_id] || 0}</span><input type="number" min="0" name="${p.id}" value="${old[p.id] || 0}"></div>`).join('');
    dialog('Состав заказа', rows, v => api(`orders/orders/${id}/items`, 'PUT', Object.entries(v).filter(([, q]) => +q > 0).map(([product_id, q]) => ({product_id, quantity: +q}))));
  },
  product(id) {
    const p = products.find(x => x.id === id) || {stocks: {}};
    const num = 'type="number" min="0" required';
    dialog(id ? 'Изменить товар' : 'Новый товар', fields([['name','Название',p.name], ['sku','Артикул',p.sku], ['category','Категория',p.category || 'Общее'], ['price','Цена',p.price,'type="number" min="0.01" step="0.01" required'], ['description','Описание',p.description,''],
      ...warehouses.map(w => ['w_' + w.id, 'Остаток: ' + w.name, p.stocks[w.id] || 0, num])]), v => {
      const body = {name: v.name, sku: v.sku, category: v.category, price: +v.price, description: v.description, stocks: Object.fromEntries(warehouses.map(w => [w.id, +v['w_' + w.id]]))};
      return api('catalog/products' + (id ? '/' + id : ''), id ? 'PUT' : 'POST', body);
    });
  },
  delProduct: id => confirm('Удалить товар?') && api('catalog/products/' + id, 'DELETE'),
  warehouse: () => dialog('Новый склад', fields([['name','Название'], ['address','Адрес']]), v => api('catalog/warehouses', 'POST', v)),
  delWarehouse: id => confirm('Удалить склад?') && api('catalog/warehouses/' + id, 'DELETE'),
  track: id => dialog('Обновить доставку', `<label>Статус<select name="status">${['Принято на складе','В пути','В сортировочном центре','Передано курьеру','Доставлено','Проблема доставки'].map(s => `<option>${s}</option>`).join('')}</select></label>` + fields([['location','Местоположение'], ['note','Комментарий','','']]), v => api('orders/shipments/' + id, 'PATCH', v)),
  profile() {
    const list = [['name','ФИО',user.name], ['phone','Телефон',user.phone]];
    if (user.role === 'user') list.push(['address','Адрес',user.address], ['card_number','Номер карты (16 цифр, пусто — не менять)','','inputmode="numeric"'], ['card_expiry','Срок (ММ/ГГ)',user.card?.expiry,'']);
    dialog('Изменить профиль', fields(list), async v => { user = await api('orders/me', 'PUT', v); });
  }
};
document.addEventListener('click', async e => {
  const el = e.target.closest('[data-a]');
  if (!el) return;
  const {a, id} = el.dataset;
  try {
    await actions[a](id);
    if (user && !['close','cart','executor','items','product','warehouse','track','profile','logout'].includes(a)) await render();
  } catch (err) { toast(err.message); }
});
start();
