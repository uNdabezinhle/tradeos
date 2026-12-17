import 'package:flutter/foundation.dart';

import 'api_client.dart';
import 'auth_state.dart';

class PortfolioState extends ChangeNotifier {
  PortfolioState(this.auth);

  final AuthState auth;
  ApiClient get api => auth.api;

  List<Map<String, dynamic>> bots = [];
  List<Map<String, dynamic>> wallet = [];
  List<Map<String, dynamic>> strategies = [];
  bool loading = false;
  String? error;
  int unreadAlerts = 0;

  Future<void> refresh() async {
    if (!auth.isAuthenticated) return;
    loading = true;
    error = null;
    notifyListeners();
    try {
      final botsRaw = await api.get('/api/v1/bots/');
      bots = _asList(botsRaw);
      final walletRaw = await api.get('/api/v1/wallet/accounts/');
      wallet = _asList(walletRaw);
      final stratRaw = await api.get('/api/v1/strategies/');
      strategies = _asList(stratRaw);
    } on ApiException catch (e) {
      error = e.message;
    } catch (e) {
      error = e.toString();
    } finally {
      loading = false;
      notifyListeners();
    }
  }

  List<Map<String, dynamic>> _asList(dynamic raw) {
    if (raw is List) {
      return raw.map((e) => Map<String, dynamic>.from(e as Map)).toList();
    }
    if (raw is Map && raw['results'] is List) {
      return (raw['results'] as List)
          .map((e) => Map<String, dynamic>.from(e as Map))
          .toList();
    }
    return [];
  }

  Future<Map<String, dynamic>> createBot(Map<String, dynamic> body) async {
    final data = await api.post('/api/v1/bots/', body: body);
    await refresh();
    return Map<String, dynamic>.from(data as Map);
  }

  /// Whether demo cash can be seeded on this server, and why not.
  Future<Map<String, dynamic>> demoCashStatus() async {
    final data = await api.get('/api/v1/wallet/seed/');
    return Map<String, dynamic>.from(data as Map);
  }

  Future<void> seedCash([String amount = '10000']) async {
    await api.post('/api/v1/wallet/seed/', body: {'amount': amount});
    await refresh();
  }

  Future<void> allocate(String botId, String amount) async {
    await api.post('/api/v1/wallet/allocate/', body: {'bot_id': botId, 'amount': amount});
    await refresh();
  }

  Future<void> deallocate(String botId, String amount) async {
    await api.post('/api/v1/wallet/deallocate/', body: {'bot_id': botId, 'amount': amount});
    await refresh();
  }

  Future<void> startBot(String id) async {
    await api.post('/api/v1/bots/$id/start/');
    await refresh();
  }

  Future<void> pauseBot(String id) async {
    await api.post('/api/v1/bots/$id/pause/');
    await refresh();
  }

  Future<void> stopBot(String id) async {
    await api.post('/api/v1/bots/$id/stop/');
    await refresh();
  }

  Future<void> liquidateBot(String id) async {
    await api.post('/api/v1/bots/$id/liquidate/');
    await refresh();
  }

  Future<List<Map<String, dynamic>>> trades(String botId) async {
    final raw = await api.get('/api/v1/bots/$botId/trades/');
    return _asList(raw);
  }

  Future<List<Map<String, dynamic>>> equity(String botId) async {
    final raw = await api.get('/api/v1/bots/$botId/equity/');
    return _asList(raw);
  }

  final Map<String, Map<String, dynamic>> _marketsCache = {};
  List<Map<String, dynamic>> presets = [];

  /// The five default indicator configurations (`GET /presets/`).
  Future<List<Map<String, dynamic>>> loadPresets() async {
    if (presets.isNotEmpty) return presets;
    final raw = await api.get('/api/v1/presets/');
    presets = _asList(raw);
    notifyListeners();
    return presets;
  }

  /// Search a venue's full market list (`GET /markets/?venue=&q=&category=`). Not cached.
  Future<Map<String, dynamic>> searchMarkets(String venue,
      {String q = '', String category = '', int limit = 100}) async {
    final params = <String, String>{
      'venue': venue,
      if (q.isNotEmpty) 'q': q,
      if (category.isNotEmpty) 'category': category,
      'limit': '$limit',
    };
    final query = params.entries
        .map((e) => '${e.key}=${Uri.encodeQueryComponent(e.value)}')
        .join('&');
    final raw = await api.get('/api/v1/markets/?$query');
    return Map<String, dynamic>.from(raw as Map);
  }

  /// Refresh a venue's full list now (MetaTrader / Alpaca use your own key).
  Future<Map<String, dynamic>> refreshMarkets(String venue) async {
    final raw = await api.post('/api/v1/markets/sync/', body: {'venue': venue});
    _marketsCache.remove(venue);
    return raw is Map ? Map<String, dynamic>.from(raw) : <String, dynamic>{};
  }

  /// Curated trading pairs for a venue (`GET /markets/?venue=`), cached per session.
  Future<Map<String, dynamic>> markets(String venue, {bool force = false}) async {
    if (!force && _marketsCache.containsKey(venue)) return _marketsCache[venue]!;
    final raw = await api.get('/api/v1/markets/?venue=$venue');
    final data = Map<String, dynamic>.from(raw as Map);
    _marketsCache[venue] = data;
    return data;
  }

  /// Demo → live checklist (`GET /bots/{id}/graduation/`).
  Future<Map<String, dynamic>> graduation(String botId) async {
    final raw = await api.get('/api/v1/bots/$botId/graduation/');
    return Map<String, dynamic>.from(raw as Map);
  }

  Future<void> promoteBot(String botId) async {
    await api.post('/api/v1/bots/$botId/promote/', body: {'acknowledge_live_risk': true});
    await refresh();
  }

  Future<void> demoteBot(String botId) async {
    await api.post('/api/v1/bots/$botId/demote/');
    await refresh();
  }

  // ------------------------------------------------------------ marketplace
  Future<Map<String, dynamic>> marketplaceListings({String sort = 'return', bool mine = false}) async {
    final raw = await api.get('/api/v1/marketplace/listings/?sort=$sort${mine ? '&mine=1' : ''}');
    return Map<String, dynamic>.from(raw as Map);
  }

  Future<Map<String, dynamic>> publishBot(Map<String, dynamic> body) async {
    final raw = await api.post('/api/v1/marketplace/listings/', body: body);
    return Map<String, dynamic>.from(raw as Map);
  }

  Future<Map<String, dynamic>> updateListing(String id, Map<String, dynamic> body) async {
    final raw = await api.patch('/api/v1/marketplace/listings/$id/', body: body);
    return Map<String, dynamic>.from(raw as Map);
  }

  Future<Map<String, dynamic>> copyListing(String id, {String? name, String? allocation}) async {
    final raw = await api.post('/api/v1/marketplace/listings/$id/copy/', body: {
      if (name != null && name.isNotEmpty) 'name': name,
      if (allocation != null && allocation.isNotEmpty) 'allocation': allocation,
    });
    await refresh();
    return Map<String, dynamic>.from(raw as Map);
  }

  Future<Map<String, dynamic>> marketplaceEarnings() async =>
      Map<String, dynamic>.from(await api.get('/api/v1/marketplace/earnings/') as Map);

  Future<Map<String, dynamic>> marketplaceCopies() async =>
      Map<String, dynamic>.from(await api.get('/api/v1/marketplace/my-copies/') as Map);

  /// Pay outstanding commission from wallet cash (oldest first).
  Future<Map<String, dynamic>> settleCommission() async {
    final raw = await api.post('/api/v1/marketplace/settle/');
    await refresh();
    return Map<String, dynamic>.from(raw as Map);
  }

  /// Creator forgives an unpaid commission.
  Future<void> waiveCommission(String chargeId) async =>
      api.post('/api/v1/marketplace/charges/$chargeId/waive/');

  // ------------------------------------------------------------ strategy builder
  Map<String, dynamic>? rulesCatalogue;

  Future<Map<String, dynamic>> loadRulesCatalogue() async {
    rulesCatalogue ??= Map<String, dynamic>.from(await api.get('/api/v1/rules/') as Map);
    return rulesCatalogue!;
  }

  Future<Map<String, dynamic>> validateRules(Map<String, dynamic> rules) async =>
      Map<String, dynamic>.from(await api.post('/api/v1/rules/validate/', body: {'rules': rules}) as Map);

  Future<List<Map<String, dynamic>>> customStrategies() async {
    final raw = await api.get('/api/v1/custom-strategies/');
    final list = raw is Map ? (raw['results'] as List? ?? []) : (raw as List);
    return list.map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<Map<String, dynamic>> saveCustomStrategy(Map<String, dynamic> body, {String? id}) async {
    final raw = id == null
        ? await api.post('/api/v1/custom-strategies/', body: body)
        : await api.patch('/api/v1/custom-strategies/$id/', body: body);
    return Map<String, dynamic>.from(raw as Map);
  }

  Future<void> deleteCustomStrategy(String id) async => api.delete('/api/v1/custom-strategies/$id/');

  // ------------------------------------------------------------ risk guard
  Future<Map<String, dynamic>> riskGuard() async =>
      Map<String, dynamic>.from(await api.get('/api/v1/risk-guard/') as Map);

  Future<Map<String, dynamic>> updateRiskGuard(Map<String, dynamic> body) async =>
      Map<String, dynamic>.from(await api.patch('/api/v1/risk-guard/', body: body) as Map);

  Future<Map<String, dynamic>> killSwitch({bool flatten = false}) async {
    final raw = await api.post('/api/v1/ops/kill-switch/', body: {'flatten': flatten});
    await refresh();
    return Map<String, dynamic>.from(raw as Map);
  }

  Future<Map<String, dynamic>> releaseKillSwitch() async =>
      Map<String, dynamic>.from(await api.post('/api/v1/risk-guard/release/') as Map);

  // ------------------------------------------------------------ alerts
  Future<Map<String, dynamic>> alerts({bool unreadOnly = false}) async {
    final raw = Map<String, dynamic>.from(
        await api.get('/api/v1/notifications/${unreadOnly ? '?unread=1' : ''}') as Map);
    unreadAlerts = (raw['unread'] as num?)?.toInt() ?? 0;
    notifyListeners();
    return raw;
  }

  Future<void> refreshUnread() async {
    try {
      await alerts(unreadOnly: true);
    } catch (_) {}
  }

  Future<void> markAlertsRead([List<String>? ids]) async {
    await api.post('/api/v1/notifications/read/', body: {if (ids != null) 'ids': ids});
    await refreshUnread();
  }

  Future<Map<String, dynamic>> alertPrefs() async =>
      Map<String, dynamic>.from(await api.get('/api/v1/notifications/preferences/') as Map);

  Future<Map<String, dynamic>> updateAlertPrefs(Map<String, dynamic> body) async =>
      Map<String, dynamic>.from(await api.patch('/api/v1/notifications/preferences/', body: body) as Map);

  Future<Map<String, dynamic>> linkTelegram() async =>
      Map<String, dynamic>.from(await api.post('/api/v1/notifications/telegram/link/') as Map);

  Future<void> unlinkTelegram() async => api.post('/api/v1/notifications/telegram/unlink/');

  Future<void> sendTestAlert() async {
    await api.post('/api/v1/notifications/test/');
    await refreshUnread();
  }

  // ------------------------------------------------------------ wallet funding
  Future<Map<String, dynamic>> fundingOverview() async =>
      Map<String, dynamic>.from(await api.get('/api/v1/wallet/funding/') as Map);

  /// Starts a Paystack checkout; returns {deposit, authorization_url}.
  Future<Map<String, dynamic>> startDeposit(String amountZar) async => Map<String, dynamic>.from(
      await api.post('/api/v1/wallet/deposits/', body: {'amount_zar': amountZar}) as Map);

  Future<Map<String, dynamic>> verifyDeposit(String reference) async {
    final raw = await api.post('/api/v1/wallet/deposits/$reference/verify/');
    await refresh();
    return Map<String, dynamic>.from(raw as Map);
  }

  Future<List<Map<String, dynamic>>> payoutBanks() async {
    final raw = await api.get('/api/v1/wallet/banks/') as Map;
    return ((raw['banks'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<void> addPayoutMethod({
    required String accountName,
    required String accountNumber,
    required String bankCode,
  }) async =>
      api.post('/api/v1/wallet/payout-methods/', body: {
        'account_name': accountName,
        'account_number': accountNumber,
        'bank_code': bankCode,
      });

  Future<void> removePayoutMethod(String id) async => api.delete('/api/v1/wallet/payout-methods/$id/');

  Future<void> requestWithdrawal(String amountUsdt, String payoutMethodId) async {
    await api.post('/api/v1/wallet/withdrawals/',
        body: {'amount_usdt': amountUsdt, 'payout_method_id': payoutMethodId});
    await refresh();
  }

  Future<void> cancelWithdrawal(String id) async {
    await api.post('/api/v1/wallet/withdrawals/$id/cancel/');
    await refresh();
  }

  // ------------------------------------------------------------ pools
  Map<String, dynamic> _m(dynamic raw) => Map<String, dynamic>.from(raw as Map);

  Future<Map<String, dynamic>> pools({bool mine = false}) async =>
      _m(await api.get('/api/v1/pools/${mine ? '?mine=1' : ''}'));

  Future<Map<String, dynamic>> pool(String id, {String? invite}) async =>
      _m(await api.get('/api/v1/pools/$id/${invite != null ? '?invite=$invite' : ''}'));

  Future<Map<String, dynamic>> poolByInvite(String code) async =>
      _m(await api.get('/api/v1/pools/join/$code/'));

  Future<Map<String, dynamic>> createPool(Map<String, dynamic> body) async {
    final r = _m(await api.post('/api/v1/pools/', body: body));
    await refresh();
    return r;
  }

  Future<Map<String, dynamic>> poolAction(String id, String action, [Map<String, dynamic>? body]) async {
    final r = _m(await api.post('/api/v1/pools/$id/$action/', body: body ?? {}));
    if (action == 'contribute' || action == 'withdraw') await refresh();
    return r;
  }

  Future<Map<String, dynamic>> updatePool(String id, Map<String, dynamic> body) async =>
      _m(await api.patch('/api/v1/pools/$id/', body: body));

  Future<Map<String, dynamic>> votePool(String id, String proposalId, bool approve) async =>
      _m(await api.post('/api/v1/pools/$id/proposals/$proposalId/vote/', body: {'approve': approve}));

  Future<List<Map<String, dynamic>>> poolTransactions(String id) async {
    final r = _m(await api.get('/api/v1/pools/$id/transactions/'));
    return _asList(r['transactions']);
  }

  /// Shadow vs backtest replay over the same candles (422 when unavailable).
  Future<Map<String, dynamic>> drift(String botId, {int days = 30}) async {
    final raw = await api.get('/api/v1/bots/$botId/drift/?days=$days');
    return Map<String, dynamic>.from(raw as Map);
  }

  /// Dashboard metrics for one bot. [range]: 24h, 7d, 30d, 90d or all.
  Future<Map<String, dynamic>> botAnalytics(String botId, {String range = '30d'}) async {
    final raw = await api.get('/api/v1/bots/$botId/analytics/?range=$range');
    return Map<String, dynamic>.from(raw as Map);
  }

  /// Every bot side by side, plus tier usage (bots used / allowed).
  Future<Map<String, dynamic>> compareBots({String range = '30d'}) async {
    final raw = await api.get('/api/v1/bots/compare/?range=$range');
    return Map<String, dynamic>.from(raw as Map);
  }

  /// Copies a bot's configuration into a new draft shadow bot.
  /// Pass [venue] (and optionally [symbol]) to copy the bot to another exchange.
  Future<Map<String, dynamic>> duplicateBot(String botId,
      {String? name, String? venue, String? symbol}) async {
    final raw = await api.post(
      '/api/v1/bots/$botId/duplicate/',
      body: {
        if (name != null && name.isNotEmpty) 'name': name,
        if (venue != null) 'venue': venue,
        if (symbol != null && symbol.isNotEmpty) 'symbol': symbol,
      },
    );
    await refresh();
    return Map<String, dynamic>.from(raw as Map);
  }

  Future<List<Map<String, dynamic>>> riskRejections(String botId) async {
    final raw = await api.get('/api/v1/bots/$botId/risk-rejections/');
    return _asList(raw);
  }

  Future<void> manualTick(String botId) async {
    await api.post('/api/v1/bots/$botId/tick/');
    await refresh();
  }

  Future<Map<String, dynamic>> runBacktestGrid(Map<String, dynamic> body) async {
    final data = await api.post('/api/v1/backtest/grid/', body: body);
    return Map<String, dynamic>.from(data as Map);
  }

  Future<String> exportTradesCsv(String botId) async {
    // ApiClient returns decoded JSON; for CSV use raw http via path that may 403 on free tier
    final res = await api.get('/api/v1/bots/$botId/trades/export/');
    if (res is String) return res;
    // If server returned JSON error shape, rethrow
    throw ApiException(403, res);
  }

  Future<Map<String, dynamic>> runBacktest(Map<String, dynamic> body) async {
    final data = await api.post('/api/v1/backtest/', body: body);
    return _awaitBacktest(data);
  }

  Future<Map<String, dynamic>> runOptimizer(Map<String, dynamic> body) async {
    final data = await api.post('/api/v1/backtest/optimize/', body: body);
    return _awaitBacktest(data);
  }

  Future<Map<String, dynamic>> runWalkForward(Map<String, dynamic> body) async {
    final data = await api.post('/api/v1/backtest/walk-forward/', body: body);
    return _awaitBacktest(data);
  }

  /// Outside DEBUG the API queues backtests on Celery and answers
  /// 202 {task_id, status: pending}; poll the status route until done.
  Future<Map<String, dynamic>> _awaitBacktest(dynamic first) async {
    var data = Map<String, dynamic>.from(first as Map);
    final taskId = data['task_id'];
    if (taskId == null || data['status'] != 'pending') return data;
    for (var i = 0; i < 120; i++) {
      await Future<void>.delayed(const Duration(seconds: 1));
      final raw = await api.get('/api/v1/backtest/$taskId/');
      data = Map<String, dynamic>.from(raw as Map);
      final state = data['status'];
      if (state == 'complete') return data;
      if (state == 'failed') throw ApiException(500, data);
    }
    throw ApiException(504, {'detail': 'Backtest is taking too long. Try fewer bars.'});
  }

  String get availableCash {
    for (final a in wallet) {
      if (a['type'] == 'user_cash') {
        return (a['available'] ?? a['balance'] ?? '0').toString();
      }
    }
    return '0';
  }

  String get allocatedTotal {
    for (final a in wallet) {
      if (a['type'] == 'user_cash') {
        return (a['allocated'] ?? '0').toString();
      }
    }
    return '0';
  }
}
