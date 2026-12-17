import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/api_client.dart';
import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import '../widgets/graduation_card.dart';
import '../widgets/grid_card.dart';
import '../widgets/publish_listing_sheet.dart';
import '../widgets/webhook_card.dart';
import '../widgets/mode_badge.dart';
import 'bot_analytics_screen.dart';
import 'bot_live_screen.dart';
import '../theme/format.dart';

class BotDetailScreen extends StatefulWidget {
  const BotDetailScreen({super.key, required this.botId, this.initial});

  final String botId;
  final Map<String, dynamic>? initial;

  @override
  State<BotDetailScreen> createState() => _BotDetailScreenState();
}

class _BotDetailScreenState extends State<BotDetailScreen> {
  Map<String, dynamic>? bot;
  List<Map<String, dynamic>> trades = [];
  List<Map<String, dynamic>> equity = [];
  List<Map<String, dynamic>> rejections = [];
  Map<String, dynamic>? drift;
  String? driftError;
  bool driftBusy = false;
  bool loading = true;
  String? error;

  @override
  void initState() {
    super.initState();
    bot = widget.initial;
    _load();
  }

  Future<void> _load() async {
    final p = context.read<PortfolioState>();
    setState(() {
      loading = true;
      error = null;
    });
    try {
      await p.refresh();
      final found = p.bots.cast<Map<String, dynamic>?>().firstWhere(
            (b) => b?['id'].toString() == widget.botId,
            orElse: () => bot,
          );
      final t = await p.trades(widget.botId);
      final e = await p.equity(widget.botId);
      final r = await p.riskRejections(widget.botId);
      if (!mounted) return;
      setState(() {
        bot = found ?? bot;
        trades = t;
        equity = e;
        rejections = r;
        loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        error = e.toString();
        loading = false;
      });
    }
  }

  Future<void> _checkDrift() async {
    setState(() {
      driftBusy = true;
      driftError = null;
    });
    try {
      final d = await context.read<PortfolioState>().drift(widget.botId);
      if (!mounted) return;
      setState(() => drift = d);
    } catch (e) {
      if (!mounted) return;
      setState(() => driftError = e is ApiException ? e.message : e.toString());
    } finally {
      if (mounted) setState(() => driftBusy = false);
    }
  }

  Widget _driftCard() {
    final d = Map<String, dynamic>.from(drift?['drift'] as Map? ?? {});
    final shadow = Map<String, dynamic>.from(drift?['shadow'] as Map? ?? {});
    final backtest = Map<String, dynamic>.from(drift?['backtest'] as Map? ?? {});
    final causes = (d['likely_causes'] as List?)?.map((c) => c.toString()).toList() ?? [];
    final verdict = d['verdict']?.toString() ?? '';
    final color = switch (verdict) {
      'aligned' => TradeosColors.profit,
      'minor' => TradeosColors.warning,
      _ => TradeosColors.loss,
    };
    Widget kv(String k, String v) => Padding(
          padding: const EdgeInsets.only(top: 6),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(k, style: const TextStyle(color: TradeosColors.textMuted, fontSize: 13)),
              Text(v, style: tabular(const TextStyle(fontWeight: FontWeight.w600, fontSize: 13))),
            ],
          ),
        );
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Expanded(
                  child: Text('Shadow vs backtest', style: TextStyle(fontWeight: FontWeight.w700)),
                ),
                TextButton(
                  onPressed: driftBusy ? null : _checkDrift,
                  child: Text(drift == null ? 'Check drift' : 'Refresh'),
                ),
              ],
            ),
            const Text(
              'Replays this bot\'s strategy over the same candles its shadow run saw.',
              style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
            ),
            if (driftBusy) const LinearProgressIndicator(),
            if (driftError != null)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(driftError!, style: const TextStyle(color: TradeosColors.warning, fontSize: 12)),
              ),
            if (drift != null) ...[
              kv('Shadow return', '${shadow['return_pct']}%'),
              kv('Backtest return', '${backtest['return_pct']}%'),
              kv('Gap', '${d['return_gap_pct']} pts'),
              kv('Trades matched', '${d['matched_trades']} (${d['match_rate_pct']}%)'),
              if (d['avg_execution_cost_bps'] != null)
                kv('Fill cost vs model', '${d['avg_execution_cost_bps']} bps'),
              const SizedBox(height: 10),
              Text(d['verdict_text']?.toString() ?? '',
                  style: TextStyle(color: color, fontWeight: FontWeight.w600)),
              for (final c in causes)
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Text('• $c', style: const TextStyle(fontSize: 12, color: TradeosColors.textMuted)),
                ),
            ],
          ],
        ),
      ),
    );
  }

  Future<void> _promptAmount({
    required String title,
    required String helper,
    required Future<void> Function(String amount) action,
  }) async {
    final controller = TextEditingController(text: '1000');
    final amount = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(title),
        content: TextField(
          controller: controller,
          keyboardType: TextInputType.number,
          decoration: InputDecoration(
            labelText: 'Amount (USDT)',
            helperText: helper,
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          ElevatedButton(
            onPressed: () => Navigator.pop(ctx, controller.text.trim()),
            child: const Text('Confirm'),
          ),
        ],
      ),
    );
    if (amount != null && amount.isNotEmpty && mounted) {
      try {
        await action(amount);
        await _load();
      } catch (e) {
        if (mounted) setState(() => error = e.toString());
      }
    }
  }

  Future<void> _allocate() async {
    await _promptAmount(
      title: 'Allocate capital',
      helper: 'From available wallet cash',
      action: (a) => context.read<PortfolioState>().allocate(widget.botId, a),
    );
  }

  Future<void> _deallocate() async {
    await _promptAmount(
      title: 'Withdraw capital',
      helper: 'Bot must be stopped with no open position',
      action: (a) => context.read<PortfolioState>().deallocate(widget.botId, a),
    );
  }

  Future<void> _confirmLiquidate() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Liquidate bot?'),
        content: const Text(
          'This closes the entire position at market and stops the bot. '
          'This action cannot be undone.',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(
            style: ElevatedButton.styleFrom(backgroundColor: TradeosColors.loss),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Liquidate'),
          ),
        ],
      ),
    );
    if (ok == true && mounted) {
      await context.read<PortfolioState>().liquidateBot(widget.botId);
      await _load();
    }
  }

  void _openLive(Map<String, dynamic> b) {
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => BotLiveScreen(botId: widget.botId, title: b['name']?.toString()),
      ),
    );
  }

  void _openAnalytics(Map<String, dynamic> b) {
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => BotAnalyticsScreen(botId: widget.botId, title: b['name']?.toString()),
      ),
    );
  }

  static const _venueNames = {
    'paper': 'Paper (real prices, simulated fills)',
    'binance': 'Binance spot',
    'binance_futures': 'Binance futures',
    'metatrader': 'MetaTrader 4/5',
    'luno': 'Luno',
    'alpaca': 'Alpaca',
    'ibkr': 'Interactive Brokers',
  };

  /// Copy this bot's setup into a new draft bot, on the same or another venue.
  Future<void> _duplicate(Map<String, dynamic> b) async {
    final portfolio = context.read<PortfolioState>();
    final nameCtrl = TextEditingController(text: '${b['name'] ?? 'Bot'} (copy)');
    String venue = '${b['venue'] ?? 'paper'}';
    String symbol = '${b['symbol'] ?? ''}';
    List<String> symbols = [symbol];
    bool loadingMarkets = false;

    Future<void> loadMarkets(StateSetter set) async {
      set(() => loadingMarkets = true);
      try {
        final m = await portfolio.markets(venue);
        final list = (m['markets'] as List? ?? [])
            .map((e) => '${(e as Map)['symbol']}')
            .toList();
        set(() {
          symbols = list.isEmpty ? [symbol] : list;
          if (!symbols.contains(symbol)) symbol = symbols.first;
        });
      } catch (_) {
        set(() => symbols = [symbol]);
      } finally {
        set(() => loadingMarkets = false);
      }
    }

    final go = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, set) => AlertDialog(
          title: const Text('Copy bot'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Copies the strategy, parameters and risk settings into a new draft '
                'shadow bot with no allocation. Pick another venue to run the same setup '
                'there.',
                style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
              ),
              TextField(
                  controller: nameCtrl, decoration: const InputDecoration(labelText: 'Name')),
              const SizedBox(height: 8),
              DropdownButtonFormField<String>(
                value: _venueNames.containsKey(venue) ? venue : 'paper',
                isExpanded: true,
                decoration: const InputDecoration(labelText: 'Venue'),
                items: [
                  for (final e in _venueNames.entries)
                    DropdownMenuItem(value: e.key, child: Text(e.value)),
                ],
                onChanged: (v) {
                  set(() => venue = v ?? venue);
                  loadMarkets(set);
                },
              ),
              const SizedBox(height: 8),
              loadingMarkets
                  ? const LinearProgressIndicator()
                  : DropdownButtonFormField<String>(
                      value: symbols.contains(symbol) ? symbol : symbols.first,
                      isExpanded: true,
                      decoration: const InputDecoration(labelText: 'Market'),
                      items: [
                        for (final s in symbols) DropdownMenuItem(value: s, child: Text(s)),
                      ],
                      onChanged: (v) => set(() => symbol = v ?? symbol),
                    ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(
              onPressed: loadingMarkets ? null : () => Navigator.pop(ctx, true),
              child: const Text('Copy'),
            ),
          ],
        ),
      ),
    );
    if (go != true || !mounted) return;
    try {
      final copy = await portfolio.duplicateBot(
        widget.botId,
        name: nameCtrl.text.trim(),
        venue: venue,
        symbol: symbol,
      );
      if (!mounted) return;
      Navigator.of(context).pushReplacement(
        MaterialPageRoute(
          builder: (_) => BotDetailScreen(botId: copy['id'].toString(), initial: copy),
        ),
      );
    } catch (e) {
      setState(() => error = e.toString());
    }
  }

  String _direction(Map<String, dynamic> b) {
    final q = double.tryParse('${b['position_quantity']}') ?? 0;
    if (q > 0) return 'LONG';
    if (q < 0) return 'SHORT';
    return 'FLAT';
  }

  @override
  Widget build(BuildContext context) {
    final b = bot ?? {};
    final mode = (b['execution_mode'] ?? 'shadow').toString();
    final status = (b['status'] ?? '').toString();
    final lastError = (b['last_error'] ?? '').toString();

    return Scaffold(
      appBar: AppBar(
        title: Text(b['name']?.toString() ?? 'Bot'),
        actions: [
          IconButton(
            tooltip: 'Live view',
            icon: const Icon(Icons.sensors),
            onPressed: () => _openLive(b),
          ),
          IconButton(
            tooltip: 'Analytics dashboard',
            icon: const Icon(Icons.insights),
            onPressed: () => _openAnalytics(b),
          ),
          PopupMenuButton<String>(
            onSelected: (v) {
              if (v == 'duplicate') _duplicate(b);
            },
            itemBuilder: (_) => const [
              PopupMenuItem(value: 'duplicate', child: Text('Copy bot / run on another venue')),
            ],
          ),
          Padding(
            padding: const EdgeInsets.only(right: 12),
            child: Center(child: ModeBadge(mode)),
          ),
        ],
      ),
      body: loading
          ? const Center(child: CircularProgressIndicator())
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  if (error != null)
                    Text(error!, style: const TextStyle(color: TradeosColors.loss)),
                  if (lastError.isNotEmpty)
                    Card(
                      color: TradeosColors.loss.withOpacity(0.12),
                      child: ListTile(
                        leading: const Icon(Icons.gavel, color: TradeosColors.warning),
                        title: const Text('Risk / engine notice'),
                        subtitle: Text(lastError),
                      ),
                    ),
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(16),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          if (b['source_listing_title'] != null)
                            Text('Copied from "${b['source_listing_title']}" · '
                                '${b['commission_pct']}% creator fee'
                                '${b['strategy_hidden'] == true ? ' · private strategy' : ''}',
                                style: const TextStyle(fontSize: 12, color: TradeosColors.accent)),
                          Text('$status · ${b['symbol']} · ${b['strategy_key']}',
                              style: const TextStyle(color: TradeosColors.textMuted)),
                          const SizedBox(height: 8),
                          Text(
                            'Allocation ${fmtAmount(b['allocation'])} · Equity ${fmtAmount(b['equity'])}',
                            style: tabular(const TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
                          ),
                          const SizedBox(height: 4),
                          Text(
                            '${_direction(b)} · Position ${b['position_quantity']} · '
                            'Realised ${fmtAmount(b['realised_pnl'])}',
                            style: tabular(const TextStyle(color: TradeosColors.textMuted)),
                          ),
                          if (b['allow_short'] == true || '${b['leverage']}' != '1.00')
                            Padding(
                              padding: const EdgeInsets.only(top: 4),
                              child: Text(
                                [
                                  if (b['allow_short'] == true) 'Long & short',
                                  if ('${b['leverage']}' != '1.00' && b['leverage'] != null)
                                    '${double.tryParse('${b['leverage']}')?.toStringAsFixed(0)}x leverage',
                                ].join(' · '),
                                style: const TextStyle(fontSize: 12, color: TradeosColors.warning),
                              ),
                            ),
                        ],
                      ),
                    ),
                  ),
                  if (status == 'running') ...[
                    const SizedBox(height: 8),
                    FilledButton.icon(
                      onPressed: () => _openLive(b),
                      icon: const Icon(Icons.sensors),
                      label: const Text('Live view'),
                    ),
                  ],
                  const SizedBox(height: 8),
                  FilledButton.tonalIcon(
                    onPressed: () => _openAnalytics(b),
                    icon: const Icon(Icons.insights),
                    label: const Text('Open analytics dashboard'),
                  ),
                  const SizedBox(height: 12),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      if (b['source_listing'] == null || b['strategy_hidden'] != true)
                        OutlinedButton.icon(
                          onPressed: () => showPublishListingSheet(context, b),
                          icon: const Icon(Icons.storefront_outlined, size: 18),
                          label: const Text('Share'),
                        ),
                      ElevatedButton(
                        onPressed: () async {
                          try {
                            await context.read<PortfolioState>().startBot(widget.botId);
                            await _load();
                            // Watch it work: open the live view straight after starting
                            if (mounted) _openLive(bot ?? b);
                          } catch (e) {
                            setState(() => error = e.toString());
                          }
                        },
                        child: const Text('Start'),
                      ),
                      OutlinedButton(
                        onPressed: () async {
                          await context.read<PortfolioState>().pauseBot(widget.botId);
                          await _load();
                        },
                        child: const Text('Pause'),
                      ),
                      OutlinedButton(
                        onPressed: () async {
                          await context.read<PortfolioState>().stopBot(widget.botId);
                          await _load();
                        },
                        child: const Text('Stop'),
                      ),
                      OutlinedButton(
                        onPressed: () async {
                          try {
                            await context.read<PortfolioState>().manualTick(widget.botId);
                            await _load();
                          } catch (e) {
                            setState(() => error = e.toString());
                          }
                        },
                        child: const Text('Tick now'),
                      ),
                      OutlinedButton(
                        onPressed: _allocate,
                        child: const Text('Allocate'),
                      ),
                      OutlinedButton(
                        onPressed: _deallocate,
                        child: const Text('Withdraw'),
                      ),
                      OutlinedButton(
                        onPressed: _confirmLiquidate,
                        child: const Text('Liquidate'),
                      ),
                      OutlinedButton(
                        onPressed: () async {
                          try {
                            final csv = await context.read<PortfolioState>().exportTradesCsv(widget.botId);
                            if (!mounted) return;
                            await showDialog(
                              context: context,
                              builder: (ctx) => AlertDialog(
                                title: const Text('Trade CSV'),
                                content: SingleChildScrollView(
                                  child: SelectableText(
                                    csv.length > 2000 ? '${csv.substring(0, 2000)}\n…' : csv,
                                    style: const TextStyle(fontSize: 11),
                                  ),
                                ),
                                actions: [
                                  TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Close')),
                                ],
                              ),
                            );
                          } catch (e) {
                            setState(() => error = e.toString());
                          }
                        },
                        child: const Text('Export CSV'),
                      ),
                    ],
                  ),
                  if (rejections.isNotEmpty) ...[
                    const SizedBox(height: 16),
                    const Text('Risk rejections', style: TextStyle(fontWeight: FontWeight.w700)),
                    const SizedBox(height: 8),
                    ...rejections.take(5).map(
                          (r) => Card(
                            color: TradeosColors.warning.withOpacity(0.08),
                            child: ListTile(
                              dense: true,
                              leading: const Icon(Icons.block, color: TradeosColors.warning, size: 20),
                              title: Text(r['reason']?.toString() ?? '', style: const TextStyle(fontSize: 13)),
                            ),
                          ),
                        ),
                  ],
                  if (b['strategy_key'] == 'tradingview') ...[
                    const SizedBox(height: 16),
                    WebhookCard(botId: widget.botId),
                  ],
                  if (b['grid'] is Map) ...[
                    const SizedBox(height: 16),
                    GridCard(grid: Map<String, dynamic>.from(b['grid'] as Map)),
                  ],
                  if (mode == 'shadow' || mode == 'live') ...[
                    const SizedBox(height: 16),
                    GraduationCard(
                      key: ValueKey('grad-$mode'),
                      botId: widget.botId,
                      onChanged: _load,
                    ),
                  ],
                  if (mode == 'shadow') ...[
                    const SizedBox(height: 16),
                    _driftCard(),
                  ],
                  const SizedBox(height: 20),
                  const Text('Equity curve', style: TextStyle(fontWeight: FontWeight.w700)),
                  const SizedBox(height: 8),
                  SizedBox(
                    height: 180,
                    child: equity.length < 2
                        ? const Center(
                            child: Text('No snapshots yet — start the bot to tick.',
                                style: TextStyle(color: TradeosColors.textMuted)),
                          )
                        : LineChart(
                            LineChartData(
                              gridData: const FlGridData(show: false),
                              titlesData: const FlTitlesData(show: false),
                              borderData: FlBorderData(show: false),
                              lineBarsData: [
                                LineChartBarData(
                                  spots: [
                                    for (var i = 0; i < equity.length; i++)
                                      FlSpot(
                                        i.toDouble(),
                                        double.tryParse('${equity[i]['equity']}') ?? 0,
                                      ),
                                  ],
                                  isCurved: true,
                                  color: TradeosColors.accent,
                                  barWidth: 2,
                                  dotData: const FlDotData(show: false),
                                ),
                              ],
                            ),
                          ),
                  ),
                  const SizedBox(height: 20),
                  const Text('Trade log', style: TextStyle(fontWeight: FontWeight.w700)),
                  const SizedBox(height: 8),
                  if (trades.isEmpty)
                    const Text('No fills yet.', style: TextStyle(color: TradeosColors.textMuted)),
                  ...trades.map((t) {
                    final side = t['side']?.toString() ?? '';
                    final isBuy = side == 'buy';
                    return Card(
                      margin: const EdgeInsets.only(bottom: 8),
                      child: ListTile(
                        dense: true,
                        title: Row(
                          children: [
                            Text(
                              side.toUpperCase(),
                              style: TextStyle(
                                color: isBuy ? TradeosColors.profit : TradeosColors.loss,
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                            const SizedBox(width: 8),
                            ModeBadge((t['execution_mode'] ?? mode).toString(), compact: true),
                          ],
                        ),
                        subtitle: Text(
                          '${t['signal_reason']}\n${t['quantity']} @ ${fmtPrice(t['price'])}  fee ${fmtAmount(t['fee'])}',
                          style: const TextStyle(fontSize: 12, color: TradeosColors.textMuted),
                        ),
                        isThreeLine: true,
                      ),
                    );
                  }),
                ],
              ),
            ),
    );
  }
}
