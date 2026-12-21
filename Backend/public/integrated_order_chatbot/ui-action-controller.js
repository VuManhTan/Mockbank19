(() => {
  const ALLOWED = new Set([
    'SHOW_MENU', 'OPEN_CART', 'CLOSE_CART', 'SEARCH_PRODUCT', 'SCROLL_TO_PRODUCT',
    'HIGHLIGHT_PRODUCT', 'OPEN_PRODUCT_DETAILS', 'ADD_TO_CART', 'REMOVE_FROM_CART', 'UPDATE_QUANTITY',
    'SELECT_TABLE', 'SELECT_PAYMENT_METHOD', 'SHOW_TABLE_SELECTION', 'SHOW_ORDER_SUMMARY', 'OPEN_CHECKOUT', 'CLOSE_CHATBOT'
  ]);
  const storageKey = () => {
    try {
      const key = 'mockbank-kiosk-chat-session';
      const session = JSON.parse(sessionStorage.getItem(key) || 'null');
      return `mockbank-ui-action-results:${session?.sessionId || 'current'}`;
    } catch { return 'mockbank-ui-action-results:current'; }
  };
  const completed = new Set();

  function validId(value) { return typeof value === 'string' && value.length > 0 && value.length <= 120; }
  function validate(action) {
    if (!action || typeof action !== 'object' || !ALLOWED.has(action.type)) return 'Unsupported UI action.';
    switch (action.type) {
      case 'SEARCH_PRODUCT': return typeof action.keyword === 'string' && action.keyword.trim().length > 0 && action.keyword.trim().length <= 100 ? null : 'Invalid search term.';
      case 'SCROLL_TO_PRODUCT':
      case 'HIGHLIGHT_PRODUCT':
      case 'OPEN_PRODUCT_DETAILS':
      case 'REMOVE_FROM_CART': return validId(action.productId) ? null : 'Invalid product ID.';
      case 'ADD_TO_CART': return validId(action.productId) && Number.isInteger(action.quantity) && action.quantity > 0 && action.quantity <= 99 && (action.note === undefined || (typeof action.note === 'string' && action.note.length <= 200)) ? null : 'Invalid add-to-cart action.';
      case 'UPDATE_QUANTITY': return validId(action.productId) && Number.isInteger(action.quantity) && action.quantity >= 0 && action.quantity <= 99 ? null : 'Invalid quantity action.';
      case 'SELECT_TABLE': return /^0[1-4]$/.test(String(action.tableId || '')) ? null : 'Invalid table.';
      case 'SELECT_PAYMENT_METHOD': return ['QR', 'CASH'].includes(String(action.paymentMethod || '').toUpperCase()) ? null : 'Invalid payment method.';
      default: return null;
    }
  }

  function dispatch(action) {
    const ui = window.MockBankOrderUI;
    if (!ui) return { success: false, message: 'Order interface is not ready.' };
    switch (action.type) {
      case 'SHOW_MENU': return { success: ui.showMenu(), message: 'Menu shown.' };
      case 'SHOW_TABLE_SELECTION': return { success: ui.showTableSelection(), message: 'Table selection shown.' };
      case 'OPEN_CART': ui.openCart(); return { success: true };
      case 'CLOSE_CART': ui.closeCart(); return { success: true };
      case 'SEARCH_PRODUCT': {
        const matches = ui.searchProducts(action.keyword);
        if (matches.length === 1) {
          const id = String(matches[0].id);
          ui.scrollToProduct(id);
          ui.highlightProduct(id);
        }
        return { success: matches.length > 0, productIds: matches.map(product => String(product.id)), message: matches.length ? 'Search results shown.' : 'No matching product.' };
      }
      case 'SCROLL_TO_PRODUCT': return { success: ui.scrollToProduct(action.productId) };
      case 'HIGHLIGHT_PRODUCT': return { success: ui.highlightProduct(action.productId) };
      case 'OPEN_PRODUCT_DETAILS': return { success: ui.openProductDetails(action.productId), message: 'Product details opened.' };
      // Cart mutations are committed by OrderManager to the session cart before
      // this response arrives. Polling applies that canonical snapshot above.
      case 'ADD_TO_CART': case 'REMOVE_FROM_CART': case 'UPDATE_QUANTITY': return { success: true, message: 'Session cart already synchronized.' };
      case 'SELECT_TABLE': return {
        success: ui.applyAssistantTableSelection
          ? ui.applyAssistantTableSelection(action.tableId)
          : true,
        message: 'Selected table shown.'
      };
      case 'SHOW_ORDER_SUMMARY': return { success: true, summary: ui.showOrderSummary() };
      case 'OPEN_CHECKOUT': return { success: ui.prepareCheckout(), message: 'Checkout prepared.' };
      case 'SELECT_PAYMENT_METHOD': return { success: ui.selectPaymentMethod(action.paymentMethod), message: 'Payment method selected.' };
      case 'CLOSE_CHATBOT': window.MockBankAssistant?.close(); return { success: true };
      default: return { success: false, message: 'Unsupported UI action.' };
    }
  }

  function readCompleted() {
    try {
      const value = JSON.parse(sessionStorage.getItem(storageKey()) || '[]');
      return Array.isArray(value) ? value.filter(item => typeof item === 'string') : [];
    } catch { return []; }
  }

  function readResults() {
    try {
      const value = JSON.parse(sessionStorage.getItem(`${storageKey()}:values`) || '{}');
      return value && typeof value === 'object' ? value : {};
    } catch { return {}; }
  }

  async function apply(requestId, actions) {
    if (!validId(requestId)) return [];
    const savedResults = readResults();
    if (completed.has(requestId)) return savedResults[requestId] || [];
    const already = new Set(readCompleted());
    if (already.has(requestId)) { completed.add(requestId); return savedResults[requestId] || []; }
    completed.add(requestId);
    await window.MockBankOrderUI?.ready;
    const results = [];
    for (const action of (Array.isArray(actions) ? actions.slice(0, 20) : [])) {
      const error = validate(action);
      const result = error ? { success: false, message: error } : await dispatch(action);
      results.push({ type: action?.type || null, ...result });
    }
    already.add(requestId);
    sessionStorage.setItem(storageKey(), JSON.stringify([...already].slice(-200)));
    savedResults[requestId] = results;
    const entries = Object.entries(savedResults).slice(-200);
    sessionStorage.setItem(`${storageKey()}:values`, JSON.stringify(Object.fromEntries(entries)));
    window.dispatchEvent(new CustomEvent('mockbank:ui-action-results', { detail: { requestId, results } }));
    return results;
  }

  function hasApplied(requestId) {
    return completed.has(requestId) || readCompleted().includes(requestId);
  }

  window.MockBankUIActionController = { apply, validate, hasApplied };
})();
