import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import '../widgets/mode_badge.dart';
import '../widgets/pnl_text.dart';
import '../theme/format.dart';
import '../widgets/axis_label.dart';

/// Per-bot analytics dashboard: KPIs, equity & drawdown, daily P&L, trade
/// statistics, position/risk usage and risk-rejection breakdown.
class BotAnalyticsScreen extends StatefulWidget {
  const BotAnalyticsScreen({super.key, required this.botId, this.title});

  final String botId;
  final String? title;

  @override
  State<BotAnalyticsScreen> createState() => _BotAnalyticsScreenState();
}

const _ranges = ['24h', '7d', '30d', '90d', 'all'];

double _num(dynamic v) => double.tryParse('${v ?? ''}') ?? 0;

String _fmt(dynamic v, {String suffix = '', String empty = '—'}) {
  if (v == null || '$v'.isEmpty) return empty;
  return '${fmtAmount(v)}$suffix';
}

class _BotAnalyticsScreenState extends State<BotAnalyticsScreen> {
  String range = '30d';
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
      final d = await context.read<PortfolioState>().botAnalytics(widget.botId, range: range);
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

  Map<String, dynamic> _map(String key) => Map<String, dynamic>.from(data?[key] as Map? ?? {});

  List<Map<String, dynamic>> _list(dynamic raw) =>
      ((raw as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();

  @override
  Widget build(BuildContext context) {
    final d = data;
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.title ?? d?['name']?.toString() ?? 'Analytics'),
        actions: [
          if (d != null)
            Padding(
              padding: const EdgeInsets.only(right: 12),
              child: Center(child: ModeBadge(d['execution_mode'].toString())),
            ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            SegmentedButton<String>(
              segments: [
                for (final r in _ranges) ButtonSegment(value: r, label: Text(r.toUpperCase())),
              ],
              selected: {range},
              showSelectedIcon: false,
              onSelectionChanged: (s) {
                setState(() => range = s.first);
                _load();
              },
            ),
            const SizedBox(height: 12),
            if (loading && d == null)
              const Padding(
                padding: EdgeInsets.all(48),
                child: Center(child: CircularProgressIndicator()),
              ),
            if (loading && d != null) const LinearProgressIndicator(),
            if (error != null) Text(error!, style: const TextStyle(color: TradeosColors.loss)),
            if (d != null) ..._dashboard(d),
          ],
        ),
      ),
    );
  }

  List<Widget> _dashboard(Map<String, dynamic> d) {
    final s = _map('summary');
    final t = _map('trades');
    final p = _map('position');
    final a = _map('activity');
    final curve = _list(d['equity_curve']);
    final daily = _list(d['daily_pnl']);

    return [
      Text(
        '${d['symbol']} · ${d['interval']} · ${d['strategy_key']} · ${d['status']}',
        style: const TextStyle(color: TradeosColors.textMuted, fontSize: 12),
      ),
      const SizedBox(height: 4),
      Text(d['disclaimer']?.toString() ?? '',
          style: const TextStyle(color: TradeosColors.warning, fontSize: 11)),
      const SizedBox(height: 12),

      // ---------------------------------------------------------------- KPIs
      _KpiGrid(tiles: [
        _Kpi('Equity', _fmt(s['equity']), sub: 'Allocated ${_fmt(s['allocation'])}'),
        _Kpi.pnl('Return (${range.toUpperCase()})', _num(s['period_return_pct']), '%',
            sub: 'P&L ${_fmt(s['period_pnl'])}'),
        _Kpi.pnl('Since start', _num(s['total_return_pct']), '%',
            sub: 'P&L ${_fmt(s['total_pnl'])}'),
        _Kpi('Buy & hold', _fmt(s['buy_and_hold_return_pct'], suffix: '%'),
            sub: 'Same period, same asset'),
        _Kpi('Max drawdown', _fmt(s['max_drawdown_pct'], suffix: '%'),
            sub: 'Now ${_fmt(s['current_drawdown_pct'], suffix: '%')}', warn: true),
        _Kpi('Sharpe', _fmt(s['sharpe']), sub: 'Sortino ${_fmt(s['sortino'])}'),
        _Kpi('Volatility', _fmt(s['volatility_pct'], suffix: '%'), sub: 'Annualised'),
        _Kpi('Win rate', _fmt(t['win_rate_pct'], suffix: '%'),
            sub: '${t['closed_trades'] ?? 0} closed trades'),
      ]),
      const SizedBox(height: 20),

      // ---------------------------------------------------------------- equity
      _title('Equity'),
      SizedBox(
        height: 200,
        child: curve.length < 2
            ? const _Empty('Not enough ticks in this range yet.')
            : LineChart(
                LineChartData(
                  gridData: const FlGridData(show: false),
                  borderData: FlBorderData(show: false),
                  titlesData: const FlTitlesData(
                    topTitles: AxisTitles(sideTitles: SideTitles(showTitles: false)),
                    rightTitles: AxisTitles(sideTitles: SideTitles(showTitles: false)),
                    bottomTitles: AxisTitles(sideTitles: SideTitles(showTitles: false)),
                    leftTitles: AxisTitles(
                      sideTitles: SideTitles(
                          showTitles: true, reservedSize: 72, getTitlesWidget: priceAxisLabel),
                    ),
                  ),
                  lineBarsData: [
                    LineChartBarData(
                      spots: [
                        for (var i = 0; i < curve.length; i++)
                          FlSpot(i.toDouble(), _num(curve[i]['equity'])),
                      ],
                      color: TradeosColors.accent,
                      barWidth: 2,
                      dotData: const FlDotData(show: false),
                      belowBarData: BarAreaData(
                        show: true,
                        color: TradeosColors.accent.withOpacity(0.08),
                      ),
                    ),
                  ],
                ),
              ),
      ),
      const SizedBox(height: 8),
      _title('Drawdown'),
      SizedBox(
        height: 90,
        child: curve.length < 2
            ? const SizedBox.shrink()
            : LineChart(
                LineChartData(
                  gridData: const FlGridData(show: false),
                  borderData: FlBorderData(show: false),
                  titlesData: const FlTitlesData(show: false),
                  maxY: 0,
                  lineBarsData: [
                    LineChartBarData(
                      spots: [
                        for (var i = 0; i < curve.length; i++)
                          FlSpot(i.toDouble(), -_num(curve[i]['drawdown_pct'])),
                      ],
                      color: TradeosColors.loss,
                      barWidth: 1.5,
                      dotData: const FlDotData(show: false),
                      belowBarData: BarAreaData(show: false),
                      aboveBarData: BarAreaData(
                        show: true,
                        color: TradeosColors.loss.withOpacity(0.15),
                      ),
                    ),
                  ],
                ),
              ),
      ),
      const SizedBox(height: 20),

      // ---------------------------------------------------------------- daily P&L
      _title('Daily P&L'),
      SizedBox(
        height: 140,
        child: daily.isEmpty
            ? const _Empty('No daily results in this range yet.')
            : BarChart(
                BarChartData(
                  gridData: const FlGridData(show: false),
                  borderData: FlBorderData(show: false),
                  titlesData: const FlTitlesData(show: false),
                  barGroups: [
                    for (var i = 0; i < daily.length; i++)
                      BarChartGroupData(x: i, barRods: [
                        BarChartRodData(
                          toY: _num(daily[i]['pnl']),
                          color: pnlColor(_num(daily[i]['pnl'])),
                          width: daily.length > 40 ? 3 : 8,
                          borderRadius: BorderRadius.zero,
                        ),
                      ]),
                  ],
                ),
              ),
      ),
      const SizedBox(height: 20),

      // ---------------------------------------------------------------- trades
      _title('Trades'),
      _StatsCard(rows: [
        ('Closed round trips', '${t['closed_trades'] ?? 0}'),
        ('Wins / losses', '${t['wins'] ?? 0} / ${t['losses'] ?? 0}'),
        ('Profit factor', _fmt(t['profit_factor'])),
        ('Expectancy per trade', _fmt(t['expectancy'])),
        ('Average win', _fmt(t['avg_win'])),
        ('Average loss', _fmt(t['avg_loss'])),
        ('Best / worst', '${_fmt(t['best_trade'])} / ${_fmt(t['worst_trade'])}'),
        ('Average holding time', _fmt(t['avg_holding_hours'], suffix: ' h')),
        ('Fills (buys / sells)', '${t['fills'] ?? 0} (${t['buys'] ?? 0} / ${t['sells'] ?? 0})'),
        ('Turnover', _fmt(t['turnover'])),
        ('Fees paid', _fmt(s['fees_paid'])),
        ('Realised / unrealised', '${_fmt(s['realised_pnl'])} / ${_fmt(s['unrealised_pnl'])}'),
      ]),
      if (_list(t['recent_round_trips']).isNotEmpty) ...[
        const SizedBox(height: 8),
        for (final rt in _list(t['recent_round_trips']))
          Card(
            margin: const EdgeInsets.only(bottom: 6),
            child: ListTile(
              dense: true,
              title: Text(
                '${rt['opened_at'].toString().substring(0, 16).replaceFirst('T', ' ')} → '
                '${rt['closed_at'].toString().substring(0, 16).replaceFirst('T', ' ')}',
                style: const TextStyle(fontSize: 12),
              ),
              subtitle: Text('${rt['entries']} entr${rt['entries'] == 1 ? 'y' : 'ies'}',
                  style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
              trailing: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  PnlText(_num(rt['pnl']), style: const TextStyle(fontSize: 13)),
                  PnlText(_num(rt['return_pct']), suffix: '%',
                      style: const TextStyle(fontSize: 11)),
                ],
              ),
            ),
          ),
      ],
      const SizedBox(height: 20),

      // ---------------------------------------------------------------- position & risk
      _title('Position & risk'),
      _StatsCard(rows: [
        ('Quantity', _fmt(p['quantity'])),
        ('Average entry', _fmt(p['average_entry'])),
        ('Mark price', _fmt(p['mark_price'])),
        ('Exposure', _fmt(p['exposure'])),
        ('Capital deployed', '${_fmt(p['deployed_pct_of_allocation'], suffix: '%')} '
            'of ${_fmt(p['max_position_pct'], suffix: '%')} cap'),
        ('Stop-loss / take-profit',
            '${_fmt(p['stop_loss_pct'], suffix: '%', empty: 'none')} / '
                '${_fmt(p['take_profit_pct'], suffix: '%', empty: 'none')}'),
        ('Drawdown limit', _fmt(p['max_drawdown_limit_pct'], suffix: '%')),
      ]),
      const SizedBox(height: 8),
      LinearProgressIndicator(
        value: (_num(p['max_position_pct']) == 0
                ? 0
                : _num(p['deployed_pct_of_allocation']) / _num(p['max_position_pct']))
            .clamp(0, 1)
            .toDouble(),
        minHeight: 6,
        backgroundColor: TradeosColors.surfaceAlt,
        color: TradeosColors.accent,
      ),
      const SizedBox(height: 20),

      // ---------------------------------------------------------------- activity
      _title('Activity'),
      _StatsCard(rows: [
        ('Ticks in range', '${a['ticks'] ?? 0}'),
        ('Last tick', _fmt(a['last_tick_at'])),
        ('Risk rejections', '${a['risk_rejections'] ?? 0}'),
      ]),
      for (final r in _list(a['top_rejection_reasons']))
        Padding(
          padding: const EdgeInsets.only(top: 4),
          child: Row(
            children: [
              const Icon(Icons.block, size: 14, color: TradeosColors.warning),
              const SizedBox(width: 6),
              Expanded(child: Text('${r['reason']}', style: const TextStyle(fontSize: 12))),
              Text('×${r['count']}', style: tabular(const TextStyle(fontSize: 12))),
            ],
          ),
        ),
      if (a['last_error'] != null)
        Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Text('Last error: ${a['last_error']}',
              style: const TextStyle(color: TradeosColors.loss, fontSize: 12)),
        ),
      const SizedBox(height: 32),
    ];
  }

  Widget _title(String t) => Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: Text(t, style: const TextStyle(fontWeight: FontWeight.w700)),
      );
}

class _Kpi {
  _Kpi(this.label, this.value, {this.sub, this.warn = false})
      : pnl = null,
        suffix = '';
  _Kpi.pnl(this.label, double this.pnl, this.suffix, {this.sub})
      : value = '',
        warn = false;

  final String label;
  final String value;
  final String? sub;
  final bool warn;
  final double? pnl;
  final String suffix;
}

class _KpiGrid extends StatelessWidget {
  const _KpiGrid({required this.tiles});

  final List<_Kpi> tiles;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(builder: (context, c) {
      final cols = c.maxWidth > 900 ? 4 : (c.maxWidth > 520 ? 3 : 2);
      final w = (c.maxWidth - (cols - 1) * 8) / cols;
      return Wrap(
        spacing: 8,
        runSpacing: 8,
        children: [
          for (final k in tiles)
            SizedBox(
              width: w,
              child: Card(
                margin: EdgeInsets.zero,
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(k.label,
                          style: const TextStyle(color: TradeosColors.textMuted, fontSize: 12)),
                      const SizedBox(height: 4),
                      if (k.pnl != null)
                        PnlText(k.pnl!, suffix: k.suffix, style: const TextStyle(fontSize: 18))
                      else
                        Text(
                          k.value,
                          style: tabular(TextStyle(
                            fontSize: 18,
                            fontWeight: FontWeight.w700,
                            color: k.warn ? TradeosColors.warning : null,
                          )),
                        ),
                      if (k.sub != null)
                        Text(k.sub!,
                            style: const TextStyle(color: TradeosColors.textMuted, fontSize: 11)),
                    ],
                  ),
                ),
              ),
            ),
        ],
      );
    });
  }
}

class _StatsCard extends StatelessWidget {
  const _StatsCard({required this.rows});

  final List<(String, String)> rows;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
        child: Column(
          children: [
            for (final (k, v) in rows)
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Text(k, style: const TextStyle(color: TradeosColors.textMuted, fontSize: 13)),
                    const SizedBox(width: 12),
                    Flexible(
                      child: Text(v,
                          textAlign: TextAlign.right,
                          style: tabular(const TextStyle(fontWeight: FontWeight.w600, fontSize: 13))),
                    ),
                  ],
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _Empty extends StatelessWidget {
  const _Empty(this.text);

  final String text;

  @override
  Widget build(BuildContext context) => Center(
        child: Text(text, style: const TextStyle(color: TradeosColors.textMuted, fontSize: 12)),
      );
}
