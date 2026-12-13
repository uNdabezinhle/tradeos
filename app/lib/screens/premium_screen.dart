import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import 'gap_bot_screen.dart';
import '../theme/format.dart';

/// Luno (ZAR) vs Binance (USDT) price gap.
class PremiumScreen extends StatefulWidget {
  const PremiumScreen({super.key});

  @override
  State<PremiumScreen> createState() => _PremiumScreenState();
}

class _PremiumScreenState extends State<PremiumScreen> {
  String asset = 'BTC';
  int hours = 168;
  Map<String, dynamic>? d;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final raw = await context.read<PortfolioState>().api.get('/api/v1/premium/?asset=$asset&hours=$hours');
      if (mounted) {
        setState(() {
          d = Map<String, dynamic>.from(raw as Map);
          error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    }
  }

  Future<void> _addAlert() async {
    var direction = 'above';
    final ctrl = TextEditingController(text: '3');
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: Text('Alert me when the $asset premium…'),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            SegmentedButton<String>(
              segments: const [
                ButtonSegment(value: 'above', label: Text('rises above')),
                ButtonSegment(value: 'below', label: Text('falls below')),
              ],
              selected: {direction},
              onSelectionChanged: (s) => setLocal(() => direction = s.first),
            ),
            TextField(
              controller: ctrl,
              keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
              decoration: const InputDecoration(labelText: 'Premium %', suffixText: '%'),
            ),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Create')),
          ],
        ),
      ),
    );
    if (ok != true || !mounted) return;
    final messenger = ScaffoldMessenger.of(context);
    try {
      await context.read<PortfolioState>().api.post('/api/v1/premium/alerts/', body: {
        'asset': asset,
        'direction': direction,
        'threshold_pct': ctrl.text.trim(),
      });
      await _load();
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.toString())));
    }
  }

  Future<void> _deleteAlert(dynamic id) async {
    await context.read<PortfolioState>().api.delete('/api/v1/premium/alerts/$id/');
    await _load();
  }

  @override
  Widget build(BuildContext context) {
    final cur = (d?['current'] as Map?)?.cast<String, dynamic>();
    final stats = Map<String, dynamic>.from((d?['stats'] as Map?) ?? {});
    final history = ((d?['history'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    final alerts = ((d?['alerts'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    final prem = double.tryParse('${cur?['premium_pct']}') ?? 0;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Luno vs Binance'),
        actions: [
          TextButton.icon(
            onPressed: () => Navigator.of(context).push(
              MaterialPageRoute(builder: (_) => GapBotScreen(asset: asset)),
            ),
            icon: const Icon(Icons.smart_toy_outlined),
            label: const Text('Demo bot'),
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _addAlert,
        icon: const Icon(Icons.add_alert_outlined),
        label: const Text('Alert'),
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(padding: const EdgeInsets.all(16), children: [
          Row(children: [
            SegmentedButton<String>(
              showSelectedIcon: false,
              segments: const [ButtonSegment(value: 'BTC', label: Text('BTC')), ButtonSegment(value: 'ETH', label: Text('ETH'))],
              selected: {asset},
              onSelectionChanged: (s) {
                setState(() => asset = s.first);
                _load();
              },
            ),
            const Spacer(),
            DropdownButton<int>(
              value: hours,
              items: const [
                DropdownMenuItem(value: 24, child: Text('24h')),
                DropdownMenuItem(value: 168, child: Text('7d')),
                DropdownMenuItem(value: 720, child: Text('30d')),
                DropdownMenuItem(value: 2160, child: Text('90d')),
              ],
              onChanged: (v) {
                setState(() => hours = v ?? 168);
                _load();
              },
            ),
          ]),
          if (error != null) Text(error!, style: const TextStyle(color: TradeosColors.loss)),
          if (d != null && cur == null)
            const Padding(
              padding: EdgeInsets.all(24),
              child: Text('No samples yet. The server records the gap every 5 minutes.',
                  style: TextStyle(color: TradeosColors.textMuted)),
            ),
          if (cur != null) ...[
            const SizedBox(height: 12),
            Text(
              '${prem >= 0 ? '+' : ''}${prem.toStringAsFixed(2)}%',
              style: tabular(TextStyle(
                fontSize: 36,
                fontWeight: FontWeight.w800,
                color: prem >= 0 ? TradeosColors.profit : TradeosColors.loss,
              )),
            ),
            Text(
              '$asset costs ${prem >= 0 ? 'more' : 'less'} on Luno than on Binance at R${fmtPrice(cur['usdtzar'])}/USDT'
              '${cur['stale'] == true ? ' (last sample is old)' : ''}',
              style: const TextStyle(fontSize: 12, color: TradeosColors.textMuted),
            ),
            const SizedBox(height: 8),
            Text(
              'Luno R${fmtPrice(cur['luno_bid'])} / R${fmtPrice(cur['luno_ask'])} · Binance ${fmtPrice(cur['binance_bid'])} / ${fmtPrice(cur['binance_ask'])} USDT',
              style: tabular(const TextStyle(fontSize: 12)),
            ),
            Text(
              'Gross edge: sell on Luno ${cur['edge_sell_luno_pct']}% · sell on Binance ${cur['edge_sell_binance_pct']}% · '
              'after ~${d!['assumed_round_trip_cost_pct']}% costs ≈ ${cur['net_edge_estimate_pct']}%',
              style: tabular(const TextStyle(fontSize: 12)),
            ),
            const SizedBox(height: 4),
            Text(
              'Range ${stats['min_pct']}% to ${stats['max_pct']}% · average ${stats['avg_pct']}% · '
              'now higher than ${stats['current_percentile']}% of the period',
              style: tabular(const TextStyle(fontSize: 12, color: TradeosColors.textMuted)),
            ),
            const SizedBox(height: 16),
            SizedBox(
              height: 180,
              child: history.length < 2
                  ? const Center(child: Text('Not enough history yet.'))
                  : LineChart(
                      LineChartData(
                        gridData: const FlGridData(show: true, drawVerticalLine: false),
                        titlesData: const FlTitlesData(
                          topTitles: AxisTitles(sideTitles: SideTitles(showTitles: false)),
                          rightTitles: AxisTitles(sideTitles: SideTitles(showTitles: false)),
                          bottomTitles: AxisTitles(sideTitles: SideTitles(showTitles: false)),
                        ),
                        borderData: FlBorderData(show: false),
                        lineBarsData: [
                          LineChartBarData(
                            spots: [
                              for (var i = 0; i < history.length; i++)
                                FlSpot(i.toDouble(), double.tryParse('${history[i]['p']}') ?? 0),
                            ],
                            isCurved: false,
                            color: TradeosColors.accent,
                            barWidth: 2,
                            dotData: const FlDotData(show: false),
                          ),
                        ],
                      ),
                    ),
            ),
          ],
          const SizedBox(height: 16),
          const Text('My alerts', style: TextStyle(fontWeight: FontWeight.w700)),
          if (alerts.isEmpty)
            const Text('None. Tap Alert to get notified when the gap moves.',
                style: TextStyle(fontSize: 12, color: TradeosColors.textMuted)),
          for (final a in alerts)
            ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              title: Text('$asset premium ${a['direction']} ${a['threshold_pct']}%'),
              subtitle: a['last_fired_at'] != null ? Text('Last fired ${a['last_fired_at']}') : null,
              trailing: IconButton(icon: const Icon(Icons.delete_outline), onPressed: () => _deleteAlert(a['id'])),
            ),
          const SizedBox(height: 12),
          if (d != null)
            Text('${d!['note']}', style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
          const SizedBox(height: 80),
        ]),
      ),
    );
  }
}
