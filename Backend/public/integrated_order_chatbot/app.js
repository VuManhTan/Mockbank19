(() => {
  const grid = document.querySelector('#product-grid');
  const panel = document.querySelector('#cart-panel');
  const scrim = document.querySelector('#scrim');
  const rows = document.querySelector('#cart-items');
  const tableSelection = document.querySelector('#table-selection');
  const chatSessionStorageKey = 'mockbank-kiosk-chat-session';
  const menuView = document.querySelector('#menu-view');
  const money = amount => `${Number(amount).toLocaleString('vi-VN')} ₫`;
  let requireTableSelection = new URLSearchParams(location.search).get('selectTable') === '1';
  const state = { products: [], cart: readCart(), filter: 'all', searchTerm: '', tableId: readTable(), cartVersion: -1 };

  function readCart() { try { const value = JSON.parse(localStorage.getItem('moc-cart') || '[]'); return Array.isArray(value) ? value : []; } catch { return []; } }
  function readTable() { const table = sessionStorage.getItem('moc-table'); return /^0[1-4]$/.test(table || '') ? table : ''; }
  function saveCart() { localStorage.setItem('moc-cart', JSON.stringify(state.cart)); renderCart(); }
  function applyRemoteCart(cart) {
    if (!cart || !Array.isArray(cart.items)) return;
    const version = Number(cart.version);
    if (Number.isFinite(version) && version < state.cartVersion) return;
    if (Number.isFinite(version)) state.cartVersion = version;
    state.cart = cart.items.map(item => ({ id:String(item.id), name:item.name, price:Number(item.price), imageUrl:item.imageUrl||'', quantity:Number(item.quantity), note:String(item.note||'') }));
    if (/^0[1-4]$/.test(String(cart.tableId||''))) { state.tableId=String(cart.tableId); sessionStorage.setItem('moc-table',state.tableId); }
    else { state.tableId=''; sessionStorage.removeItem('moc-table'); }
    saveCart(); showCurrentStep();
  }
  async function bootstrapCart() {
    const assistant = window.MockBankAssistant;
    if (!assistant) return;
    const cart = await assistant.mutateCart({ type:'REPLACE_CART', items:readCart(), tableId:readTable() });
    applyRemoteCart(cart);
  }
  async function syncMutation(action, fallback) {
    if (window.MockBankAssistant?.mutateCart) {
      try { await window.MockBankAssistant.mutateCart(action); return true; }
      catch (error) { showToast(error.message || 'Không đồng bộ được giỏ hàng'); return false; }
    }
    return fallback();
  }
  let cartRefreshInFlight = false;
  async function refreshPairedCart() {
    if (cartRefreshInFlight) return;
    let session;
    try { session = JSON.parse(sessionStorage.getItem(chatSessionStorageKey) || 'null'); } catch { return; }
    if (!session?.sessionId || !session?.sessionToken) return;
    cartRefreshInFlight = true;
    try {
      const response = await apiFetch(`/api/chatbot/sessions/${encodeURIComponent(session.sessionId)}/cart`, {
        headers: { 'X-Chat-Session-Token': session.sessionToken }
      });
      const data = await response.json();
      if (response.ok && data.success && Number(data.cart?.version) > state.cartVersion) applyRemoteCart(data.cart);
    } catch { /* Keep the cached cart visible while the backend is unreachable. */ }
    finally { cartRefreshInFlight = false; }
  }
  function escape(value) { return String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
  function showToast(message) { const toast = document.querySelector('#toast'); toast.textContent = message; toast.classList.add('show'); clearTimeout(showToast.timer); showToast.timer = setTimeout(() => toast.classList.remove('show'), 2200); }
  function safeImage(product, cls = '') { return product.imageUrl ? `<img class="${cls}" src="${escape(product.imageUrl)}" alt="${escape(product.name)}" loading="lazy" onerror="this.style.display='none'">` : ''; }
  function normalize(value) { return String(value ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/g, 'd').replace(/Đ/g, 'D').toLocaleLowerCase('vi-VN').trim(); }
  function showCurrentStep() {
    const hasTable = Boolean(state.tableId) && !requireTableSelection;
    tableSelection.hidden = hasTable;
    menuView.hidden = !hasTable;
    document.querySelector('#selected-table-label').textContent = `Bàn ${state.tableId}`;
    document.querySelector('#cart-table-label').textContent = state.tableId || '--';
  }
  function renderProducts() {
    const menuCategories = ['rice','food','noodles','drinks'];
    const products = state.products.filter(item => menuCategories.includes(item.category) && (state.filter === 'all' || item.category === state.filter) && (!state.searchTerm || normalize(item.name).includes(normalize(state.searchTerm))));
    if (!products.length) { grid.innerHTML = `<div class="empty-products">${state.searchTerm ? 'Không tìm thấy món phù hợp.' : 'Thực đơn đang được cập nhật. Vui lòng quay lại sau.'}</div>`; return; }
    grid.innerHTML = products.map(item => `<article class="product-card" data-product-id="${escape(item.id)}">
      <div class="product-image">${safeImage(item)}<span class="product-tag">${escape(item.tag || item.categoryName || 'MÓN NGON')}</span></div>
      <div class="product-body"><div class="product-meta"><div><h3 class="product-name">${escape(item.name)}</h3><p class="product-category">${escape(item.categoryName || 'Món ngon')}</p></div><span class="product-price">${money(item.price)}</span></div>
      <p class="product-description">${escape(item.description || 'Được chuẩn bị tươi ngon khi bạn gọi món.')}</p><div class="product-extra"><span>Khẩu phần: ${escape(item.portion || '1 phần')}</span><span>${escape(item.feature || '')}</span></div>
      <div class="product-actions"><button class="detail-button" type="button" data-detail="${escape(item.id)}">Chi tiết</button><button class="add-button" type="button" data-add="${escape(item.id)}">Thêm vào giỏ　+</button></div></div></article>`).join('');
  }
  function renderCart() {
    const count = state.cart.reduce((total, item) => total + Number(item.quantity || 0), 0);
    const total = state.cart.reduce((sum, item) => sum + Number(item.price || 0) * Number(item.quantity || 0), 0);
    document.querySelector('#cart-count').textContent = count;
    document.querySelector('#cart-total').textContent = money(total);
    document.querySelector('#checkout').disabled = count === 0 || !state.tableId;
    rows.innerHTML = state.cart.length ? state.cart.map(item => `<article class="cart-row">
      <div class="cart-thumb">${safeImage(item)}</div><div class="cart-info"><strong>${escape(item.name)}</strong><p>${money(item.price)} / phần</p>
      <div class="quantity"><button type="button" data-qty="-1" data-id="${escape(item.id)}" aria-label="Giảm số lượng">−</button><span>${Number(item.quantity)}</span><button type="button" data-qty="1" data-id="${escape(item.id)}" aria-label="Tăng số lượng">+</button></div>
      <input class="cart-note" data-note="${escape(item.id)}" maxlength="200" placeholder="Ghi chú món (ít cay, không hành…)" value="${escape(item.note || '')}"></div>
      <div class="cart-side"><span class="cart-price">${money(Number(item.price) * Number(item.quantity))}</span><button class="remove-item" data-remove="${escape(item.id)}" type="button">Xóa</button></div></article>`).join('') : '<div class="cart-empty">Giỏ hàng đang trống.<br>Chọn một món ngon trong thực đơn nhé.</div>';
  }
  function toggleCart(open) { panel.classList.toggle('open', open); scrim.classList.toggle('open', open); panel.setAttribute('aria-hidden', String(!open)); document.body.style.overflow = open ? 'hidden' : ''; }
  function addProduct(product, quantity = 1, note = '') {
    const amount = Number(quantity);
    if (!Number.isInteger(amount) || amount < 1 || amount > 99) return false;
    if (window.MockBankAssistant?.mutateCart) return syncMutation({ type:'ADD_ITEM', productId:String(product.id), quantity:amount, note:String(note||'') }, () => false);
    const existing = state.cart.find(item => item.id === String(product.id));
    if (existing && existing.quantity + amount > 99) return false;
    if (existing) { existing.quantity += amount; if (note) existing.note = String(note).slice(0, 200); }
    else state.cart.push({ id: String(product.id), name: product.name, price: Number(product.price), imageUrl: product.imageUrl || '', quantity: amount, note: String(note || '').slice(0, 200) });
    saveCart(); showToast(`${product.name} đã được thêm vào giỏ`); return true;
  }
  function productById(productId) { return state.products.find(item => String(item.id) === String(productId) && item.active !== false) || null; }
  function showMenu() { menuView.hidden = false; tableSelection.hidden = true; menuView.scrollIntoView({ behavior: 'smooth', block: 'start' }); return true; }
  function showTableSelection() { tableSelection.hidden = false; menuView.hidden = true; window.scrollTo({ top: 0, behavior: 'smooth' }); return true; }
  function searchProducts(keyword) { state.searchTerm = String(keyword || '').trim().slice(0, 100); state.filter = 'all'; document.querySelector('.filter.active')?.classList.remove('active'); document.querySelector('.filter[data-filter="all"]')?.classList.add('active'); showMenu(); renderProducts(); return state.products.filter(item => ['rice','food','noodles','drinks'].includes(item.category) && normalize(item.name).includes(normalize(state.searchTerm))); }
  function scrollToProduct(productId) { showMenu(); const card = grid.querySelector(`[data-product-id="${CSS.escape(String(productId))}"]`); if (!card) return false; card.scrollIntoView({ behavior: 'smooth', block: 'center' }); return true; }
  function highlightProduct(productId) { const card = grid.querySelector(`[data-product-id="${CSS.escape(String(productId))}"]`); if (!card) return false; card.classList.add('voice-highlight'); clearTimeout(card.highlightTimer); card.highlightTimer = setTimeout(() => card.classList.remove('voice-highlight'), 2400); return true; }
  function openProductDetails(productId) {
    const item = productById(productId);
    if (!item) return false;
    showMenu();
    document.querySelector('#dish-detail').innerHTML = `<div class="dish-detail-image">${safeImage(item)}</div><div class="dish-detail-copy"><p class="eyebrow">${escape(item.categoryName || 'THỰC ĐƠN')}</p><h2>${escape(item.name)}</h2><strong>${money(item.price)}</strong><p>${escape(item.description || '')}</p><p><strong>Khẩu phần:</strong> ${escape(item.portion || '1 phần')}<br><strong>Đặc điểm:</strong> ${escape(item.feature || 'Nấu mới khi gọi')}</p><button class="add-button" data-dialog-add="${escape(item.id)}" type="button">Thêm vào giỏ</button></div>`;
    const dialog = document.querySelector('#dish-dialog');
    if (!dialog.open) dialog.showModal();
    return true;
  }
  function removeFromCart(productId) { if (window.MockBankAssistant?.mutateCart) return syncMutation({type:'REMOVE_ITEM',productId:String(productId)},()=>false); const before = state.cart.length; state.cart = state.cart.filter(item => item.id !== String(productId)); if (state.cart.length === before) return false; saveCart(); return true; }
  function updateQuantity(productId, quantity) { const item = state.cart.find(entry => entry.id === String(productId)); const amount = Number(quantity); if (!Number.isInteger(amount) || amount < 0 || amount > 99) return false; if (window.MockBankAssistant?.mutateCart) return syncMutation({type:'SET_QUANTITY',productId:String(productId),quantity:amount},()=>false); if (!item) return false; if (amount === 0) return removeFromCart(productId); item.quantity = amount; saveCart(); return true; }
  function selectTable(tableId) { const id = String(tableId || ''); if (!/^0[1-4]$/.test(id)) return false; if (requireTableSelection) { requireTableSelection = false; state.tableId = id; sessionStorage.setItem('moc-table', id); const url = new URL(location.href); url.searchParams.delete('selectTable'); history.replaceState(null, '', `${url.pathname}${url.search}${url.hash}`); showCurrentStep(); showMenu(); if (window.MockBankAssistant?.mutateCart) syncMutation({type:'SELECT_TABLE',tableId:id},()=>false); return true; } if (window.MockBankAssistant?.mutateCart) return syncMutation({type:'SELECT_TABLE',tableId:id},()=>false); state.tableId = id; sessionStorage.setItem('moc-table', id); showCurrentStep(); showMenu(); return true; }
  function orderSummary() { return { tableId: state.tableId, items: state.cart.map(item => ({ id: item.id, name: item.name, quantity: item.quantity, price: item.price, subtotal: Number(item.price) * Number(item.quantity) })), total: state.cart.reduce((sum, item) => sum + Number(item.price) * Number(item.quantity), 0) }; }
  function prepareCheckoutDraft() { if (!state.tableId || !state.cart.length) { showToast('Chọn bàn và thêm món trước khi thanh toán.'); return false; } sessionStorage.removeItem('moc-checkout-order'); sessionStorage.removeItem('moc-order-request-id'); sessionStorage.setItem('moc-checkout-draft', JSON.stringify({ tableId: state.tableId, items: state.cart })); return true; }
  function startCheckout() { if (!prepareCheckoutDraft()) return false; location.href = '/integrated_order_chatbot/checkout.html'; return true; }
  window.MockBankOrderUI = {
    showMenu, showTableSelection, openCart: () => toggleCart(true), closeCart: () => toggleCart(false), searchProducts, applyRemoteCart, bootstrapCart,
    scrollToProduct, highlightProduct, openProductDetails,
    addToCart(productId, quantity, note) { if (!state.tableId) return false; const product = productById(productId); return product ? addProduct(product, quantity, note) : false; },
    removeFromCart, updateQuantity, selectTable,
    showOrderSummary() { toggleCart(true); return orderSummary(); },
    openCheckout: startCheckout, prepareCheckout: prepareCheckoutDraft,
    navigateCheckout() { location.href = '/integrated_order_chatbot/checkout.html'; },
    getState: orderSummary
  };
  async function loadProducts() {
    try { const response = await apiFetch('/api/products'); const data = await response.json(); if (!response.ok) throw new Error(data.message || 'Không tải được thực đơn'); state.products = data.products || []; const validIds = new Set(state.products.filter(item => ['rice','food','noodles','drinks'].includes(item.category)).map(item => String(item.id))); state.cart = state.cart.filter(item => validIds.has(String(item.id))); saveCart(); renderProducts(); }
    catch (error) { grid.innerHTML = `<div class="empty-products">${escape(error.message)}. Vui lòng tải lại trang.</div>`; }
  }

  document.querySelectorAll('[data-table]').forEach(button => button.addEventListener('click', () => selectTable(button.dataset.table)));
  document.querySelector('#change-table').addEventListener('click', () => { tableSelection.hidden = false; menuView.hidden = true; window.scrollTo({ top: 0, behavior: 'smooth' }); });
  grid.addEventListener('click', event => {
    const add = event.target.closest('[data-add]'); const detail = event.target.closest('[data-detail]');
    if (add) { const item = state.products.find(product => String(product.id) === add.dataset.add); if (item) addProduct(item); }
    if (detail) openProductDetails(detail.dataset.detail);
  });
  document.querySelector('#dish-detail').addEventListener('click', event => { const button = event.target.closest('[data-dialog-add]'); if (!button) return; const item = state.products.find(product => String(product.id) === button.dataset.dialogAdd); if (item) addProduct(item); document.querySelector('#dish-dialog').close(); });
  document.querySelector('#close-dish').addEventListener('click', () => document.querySelector('#dish-dialog').close());
  rows.addEventListener('change', event => { const input = event.target.closest('[data-note]'); if (!input) return; const item = state.cart.find(entry => entry.id === input.dataset.note); if (!item) return; if (window.MockBankAssistant?.mutateCart) syncMutation({type:'SET_NOTE',productId:item.id,note:input.value},()=>false); else { item.note=input.value; localStorage.setItem('moc-cart',JSON.stringify(state.cart)); } });
  window.addEventListener('storage', event => {
    if (event.key !== 'moc-cart') return;
    state.cart = readCart();
    renderCart();
  });
  rows.addEventListener('click', event => { const quantity = event.target.closest('[data-qty]'); const remove = event.target.closest('[data-remove]'); if (quantity) { const item = state.cart.find(entry => entry.id === quantity.dataset.id); if (item) updateQuantity(item.id, item.quantity + Number(quantity.dataset.qty)); } else if (remove) removeFromCart(remove.dataset.remove); });
  document.querySelectorAll('.filter').forEach(button => button.addEventListener('click', () => { document.querySelector('.filter.active')?.classList.remove('active'); button.classList.add('active'); state.filter = button.dataset.filter; state.searchTerm = ''; renderProducts(); }));
  document.querySelector('#open-cart').addEventListener('click', () => toggleCart(true)); document.querySelector('#close-cart').addEventListener('click', () => toggleCart(false)); scrim.addEventListener('click', () => toggleCart(false)); document.addEventListener('keydown', event => { if (event.key === 'Escape') toggleCart(false); });
  document.querySelector('#checkout').addEventListener('click', startCheckout);
  showCurrentStep(); renderCart(); window.MockBankOrderUI.ready = loadProducts();
  setInterval(refreshPairedCart, 1800);
})();
