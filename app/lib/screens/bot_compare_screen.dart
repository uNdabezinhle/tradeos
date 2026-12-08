import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import '../widgets/mode_badge.dart';
import '../widgets/pnl_text.dart';
import 'bot_analytics_screen.dart';
import 'create_bot_wizard.dart';

/// All bots side by side: return, drawdown, Sharpe, win rate and a sparkline,
/// sortable, with tier usage and a shortcut to each bot's dashboard.
class BotCompareScreen extends StatefulWidget {
  const BotCompareScreen({super.key});

  @override
  State<BotCompareScreen> createState() => _BotCompareScreenState();
}

enum _Sort { returnPct, drawdown, sharpe, winRate, name }

class _BotCompareScreenState extends State<BotCompareScreen> {
  String range = '30d';
  _Sort sort = _Sort.returnPct;
  Map<String, dynamic>? data;
  bool loading = true;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final d = await context.read<PortfolioState>().compareBots(range: range);
      if (!mounted) return;
      setState(() {
        data = d;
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

  double _n(dynamic v) => double.tryParse('${v ?? ''}') ?? double.negativeInfinity;

  List<Map<String, dynamic>> get _rows {
    final rows = ((data?['bots'] as List?) ?? [])
        .map((e) => Map<String, dynamic>.from(e as Map))
        .toList();
    int byDesc(String k, Map<String, dynamic> a, Map<String, dynamic> b) =>
        _n(b[k]).compareTo(_n(a[k]));
    switch (sort) {
      case _Sort.returnPct:
        rows.sort((a, b) => byDesc('return_pct', a, b));
      case _Sort.drawdown:
        rows.sort((a, b) => _n(a['max_drawdown_pct']).compareTo(_n(b['max_drawdown_pct'])));
      case _Sort.sharpe:
        rows.sort((a, b) => byDesc('sharpe', a, b));
      case _Sort.winRate:
        rows.sort((a, b) => byDesc('win_rate_pct', a, b));
      case _Sort.name:
        rows.sort((a, b) => '${a['name']}'.toLowerCase().compareTo('${b['name']}'.toLowerCase()));
    }
    return rows;
  }

  @override
  Widget build(BuildContext context) {
    final limits = Map<String, dynamic>.from(data?['limits'] as Map? ?? {});
    final shadow = Map<String, dynamic>.from(limits['shadow_bots'] as Map? ?? {});
    final used = shadow['used'] ?? 0;
    final cap = shadow['limit'];
    final atLimit = cap != null && used is num && used >= (cap as num);
    final rows = _rows;

    return Scaffold(
      appBar: AppBar(title: const Text('Compare bots')),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: atLimit
            ? null
            : () async {
                await Navigator.of(context).push(
                  MaterialPageRoute(builder: (_) => const CreateBotWizard()),
                );
                await _load();
              },
        icon: const Icon(Icons.add),
        label: const Text('New bot'),
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 96),
          children: [
            if (limits.isNotEmpty)
              Card(
                child: ListTile(
                  leading: const Icon(Icons.smart_toy_outlined),
                  title: Text('${limits['tier']} plan'),
                  subtitle: Text(
                    cap == null
                        ? '$used active shadow bots · unlimited'
                        : '$used of $cap active shadow bots used'
                            '${atLimit ? ' · stop a bot or upgrade to add more' : ''}',
                    style: TextStyle(
                      color: atLimit ? TradeosColors.warning : TradeosColors.textMuted,
                      fontSize: 12,
                    ),
                  ),
                ),
              ),
            const SizedBox(height: 8),
            Row(
              children: [
                Expanded(
                  child: DropdownButtonFormField<String>(
                    value: range,
                    decoration: const InputDecoration(labelText: 'Period'),
                    items: const [
                      DropdownMenuItem(value: '24h', child: Text('24 hours')),
                      DropdownMenuItem(value: '7d', child: Text('7 days')),
                      DropdownMenuItem(value: '30d', child: Text('30 days')),
                      DropdownMenuItem(value: '90d', child: Text('90 days')),
                      DropdownMenuItem(value: 'all', child: Text('All time')),
                    ],
                    onChanged: (v) {
                      setState(() => range = v ?? range);
                      _load();
                    },
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: DropdownButtonFormField<_Sort>(
                    value: sort,
                    decoration: const InputDecoration(labelText: 'Sort by'),
                    items: const [
                      DropdownMenuItem(value: _Sort.returnPct, child: Text('Return')),
                      DropdownMenuItem(value: _Sort.drawdown, child: Text('Lowest drawdown')),
                      DropdownMenuItem(value: _Sort.sharpe, child: Text('Sharpe')),
                      DropdownMenuItem(value: _Sort.winRate, child: Text('Win rate')),
                      DropdownMenuItem(value: _Sort.name, child: Text('Name')),
                    ],
                    onChanged: (v) => setState(() => sort = v ?? sort),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            if (loading) const LinearProgressIndicator(),
            if (error != null) Text(error!, style: const TextStyle(color: TradeosColors.loss)),
            if (!loading && rows.isEmpty)
              const Padding(
                padding: EdgeInsets.all(32),
                child: Center(
                  child: Text('No bots yet. Create one to start comparing.',
                      style: TextStyle(color: TradeosColors.textMuted)),
                ),
              ),
            for (final r in rows) _BotRow(row: r, range: range),
            if (rows.isNotEmpty)
              const Padding(
                padding: EdgeInsets.only(top: 8),
                child: Text(
                  'Shadow results use simulated fills. Not indicative of future performance.',
                  style: TextStyle(color: TradeosColors.textMuted, fontSize: 11),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _BotRow extends StatelessWidget {
  const _BotRow({required this.row, required this.range});

  final Map<String, dynamic> row;
  final String range;

  double _num(dynamic v) => double.tryParse('${v ?? ''}') ?? 0;

  @override
  Widget build(BuildContext context) {
    final spark = ((row['sparkline'] as List?) ?? []).map(_num).toList();
    final ret = _num(row['return_pct']);
    return Card(
      child: InkWell(
        onTap: () => Navigator.of(context).push(
          MaterialPageRoute(
            builder: (_) => BotAnalyticsScreen(
              botId: row['bot_id'].toString(),
              title: row['name']?.toString(),
            ),
          ),
        ),
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      row['name']?.toString() ?? 'Bot',
                      style: const TextStyle(fontWeight: FontWeight.w700),
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  ModeBadge(row['execution_mode'].toString(), compact: true),
                ],
              ),
              Text(
                '${row['symbol']} · ${row['strategy_key']} · ${row['status']}',
                style: const TextStyle(color: TradeosColors.textMuted, fontSize: 12),
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: Wrap(
                      spacing: 16,
                      runSpacing: 4,
                      children: [
                        _stat('Return', PnlText(ret, suffix: '%')),
                        _stat('Max DD', Text('${row['max_drawdown_pct']}%')),
                        _stat('Sharpe', Text('${row['sharpe'] ?? '—'}')),
                        _stat('Win rate',
                            Text(row['win_rate_pct'] == null ? '—' : '${row['win_rate_pct']}%')),
                        _stat('Trades', Text('${row['closed_trades']}')),
                      ],
                    ),
                  ),
                  SizedBox(
                    width: 90,
                    height: 36,
                    child: spark.length < 2
                        ? const SizedBox.shrink()
                        : LineChart(
                            LineChartData(
                              gridData: const FlGridData(show: false),
                              titlesData: const FlTitlesData(show: false),
                              borderData: FlBorderData(show: false),
                              lineTouchData: const LineTouchData(enabled: false),
                              lineBarsData: [
                                LineChartBarData(
                                  spots: [
                                    for (var i = 0; i < spark.length; i++)
                                      FlSpot(i.toDouble(), spark[i]),
                                  ],
                                  color: pnlColor(ret),
                                  barWidth: 1.5,
                                  dotData: const FlDotData(show: false),
                                ),
                              ],
                            ),
                          ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _stat(String label, Widget value) => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(label, style: const TextStyle(color: TradeosColors.textMuted, fontSize: 11)),
          DefaultTextStyle.merge(
            style: tabular(const TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
            child: value,
          ),
        ],
      );
}
