const query = new URLSearchParams(location.search)
if (
  location.pathname.startsWith('/planner') ||
  ['page', 'day', 'plan', 'orders', 'engineers'].some((key) => query.has(key))
) {
  document.title = 'МитяGo · Расширенное планирование'
  void import('./advanced')
} else {
  void import('./dispatch/Desk')
}
