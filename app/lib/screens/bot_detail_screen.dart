import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import '../widgets/mode_badge.dart';
import 'bot_analytics_screen.dart';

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

  void _openAnalytics(Map<String, dynamic> b) {
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => BotAnalyticsScreen(botId: widget.botId, title: b['name']?.toString()),
      ),
    );
  }

  Future<void> _duplicate(Map<String, dynamic> b) async {
    final ctrl = TextEditingController(text: '${b['name'] ?? 'Bot'} (copy)');
    final name = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Duplicate bot'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Copies the strategy, parameters and risk settings into a new draft '
              'shadow bot with no allocation.',
              style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
            ),
            TextField(controller: ctrl, decoration: const InputDecoration(labelText: 'Name')),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, ctrl.text.trim()), child: const Text('Duplicate')),
        ],
      ),
    );
    if (name == null || !mounted) return;
    try {
      final copy = await context.read<PortfolioState>().duplicateBot(widget.botId, name: name);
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
            tooltip: 'Analytics dashboard',
            icon: const Icon(Icons.insights),
            onPressed: () => _openAnalytics(b),
          ),
          PopupMenuButton<String>(
            onSelected: (v) {
              if (v == 'duplicate') _duplicate(b);
            },
            itemBuilder: (_) => const [
              PopupMenuItem(value: 'duplicate', child: Text('Duplicate bot')),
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
                          Text('$status · ${b['symbol']} · ${b['strategy_key']}',
                              style: const TextStyle(color: TradeosColors.textMuted)),
                          const SizedBox(height: 8),
                          Text(
                            'Allocation ${b['allocation']} · Equity ${b['equity']}',
                            style: tabular(const TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
                          ),
                          const SizedBox(height: 4),
                          Text(
                            'Position ${b['position_quantity']} · Realised ${b['realised_pnl']}',
                            style: tabular(const TextStyle(color: TradeosColors.textMuted)),
                          ),
                        ],
                      ),
                    ),
                  ),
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
                      ElevatedButton(
                        onPressed: () async {
                          try {
                            await context.read<PortfolioState>().startBot(widget.botId);
                            await _load();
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
                          '${t['signal_reason']}\n${t['quantity']} @ ${t['price']}  fee ${t['fee']}',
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
