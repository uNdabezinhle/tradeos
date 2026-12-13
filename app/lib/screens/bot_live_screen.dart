import 'dart:async';

import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/auth_state.dart';
import '../services/feed_socket.dart';
import '../theme/tokens.dart';
import '../widgets/mode_badge.dart';
import '../theme/format.dart';
import '../widgets/axis_label.dart';

/// Live view of one bot: streaming price with buy/sell markers and entry
/// line, equity updated on every tick, a countdown to the next decision and
/// a running log of the bot's decisions.
class BotLiveScreen extends StatefulWidget {
  const BotLiveScreen({super.key, required this.botId, this.title});

  final String botId;
  final String? title;

  @override
  State<BotLiveScreen> createState() => _BotLiveScreenState();
}

const _intervalSeconds = {
  '1m': 60,
  '5m': 300,
  '15m': 900,
  '1h': 3600,
  '4h': 14400,
  '1d': 86400,
};

const _maxLivePoints = 600;

class _Point {
  _Point(this.t, this.v);
  final double t; // seconds since epoch
  final double v;
}

class _Fill {
  _Fill(this.t, this.side, this.price);
  final double t;
  final String side;
  final double price;
}

class _Event {
  _Event(this.at, this.intent, this.allowed, this.reason, this.fill);
  final DateTime at;
  final String intent;
  final bool allowed;
  final String reason;
  final Map<String, dynamic>? fill;
}

double _d(dynamic v) => double.tryParse('${v ?? ''}') ?? 0;

double _isoSeconds(dynamic iso) =>
    (DateTime.tryParse('${iso ?? ''}')?.millisecondsSinceEpoch ?? 0) / 1000;

class _BotLiveScreenState extends State<BotLiveScreen> {
  FeedSocket? _feed;
  StreamSubscription<Map<String, dynamic>>? _sub;
  Timer? _clock;

  Map<String, dynamic>? info;
  final List<_Point> candles = [];
  final List<_Point> live = [];
  final List<_Point> equity = [];
  final List<_Fill> fills = [];
  final List<_Event> events = [];
  double? bid, ask, mid, prevMid;
  double entry = 0;
  double qty = 0;
  DateTime? nextTickAt;
  DateTime? lastQuoteAt;
  bool connected = false;
  String? notice;

  @override
  void initState() {
    super.initState();
    final auth = context.read<AuthState>();
    _feed = FeedSocket(auth.api);
    _sub = _feed!.events.listen(_onEvent);
    _feed!.subscribe(widget.botId);
    _feed!.connect();
    _clock = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted) setState(() {});
    });
  }

  @override
  void dispose() {
    _clock?.cancel();
    _feed?.unsubscribe(widget.botId);
    _sub?.cancel();
    _feed?.dispose();
    super.dispose();
  }

  void _onEvent(Map<String, dynamic> e) {
    final type = e['type'];
    if (type == 'connected') {
      setState(() => connected = true);
      return;
    }
    if (type == 'disconnected') {
      setState(() => connected = false);
      return;
    }
    if (e['bot_id']?.toString() != widget.botId) return;
    switch (type) {
      case 'bot.snapshot':
        _applySnapshot(e);
      case 'market.quote':
        _applyQuote(e);
      case 'bot.tick':
        _applyTick(e);
      case 'error':
        setState(() => notice = e['detail']?.toString());
    }
  }

  void _applySnapshot(Map<String, dynamic> s) {
    setState(() {
      info = s;
      notice = null;
      candles
        ..clear()
        ..addAll(((s['candles'] as List?) ?? []).map((c) {
          final m = Map<String, dynamic>.from(c as Map);
          return _Point(_d(m['t']), _d(m['c']));
        }));
      equity
        ..clear()
        ..addAll(((s['equity'] as List?) ?? []).map((p) {
          final m = Map<String, dynamic>.from(p as Map);
          return _Point(_isoSeconds(m['t']), _d(m['equity']));
        }));
      fills
        ..clear()
        ..addAll(((s['trades'] as List?) ?? []).map((t) {
          final m = Map<String, dynamic>.from(t as Map);
          return _Fill(_isoSeconds(m['t']), m['side'].toString(), _d(m['price']));
        }));
      final pos = Map<String, dynamic>.from(s['position'] as Map? ?? {});
      qty = _d(pos['quantity']);
      entry = _d(pos['average_entry']);
      nextTickAt = DateTime.tryParse('${s['next_tick_at'] ?? ''}')?.toLocal();
    });
  }

  void _applyQuote(Map<String, dynamic> q) {
    final m = _d(q['mid']);
    if (m <= 0) return;
    setState(() {
      prevMid = mid;
      mid = m;
      bid = _d(q['bid']);
      ask = _d(q['ask']);
      lastQuoteAt = DateTime.now();
      notice = null;
      final t = _d(q['ts']) > 0 ? _d(q['ts']) : DateTime.now().millisecondsSinceEpoch / 1000;
      if (live.isEmpty || live.last.t < t) live.add(_Point(t, m));
      if (live.length > _maxLivePoints) live.removeRange(0, live.length - _maxLivePoints);
    });
  }

  void _applyTick(Map<String, dynamic> t) {
    final ts = _d(t['ts']) > 0 ? _d(t['ts']) : DateTime.now().millisecondsSinceEpoch / 1000;
    final fill = t['fill'] == null ? null : Map<String, dynamic>.from(t['fill'] as Map);
    setState(() {
      if (_d(t['equity']) > 0) equity.add(_Point(ts, _d(t['equity'])));
      if (fill != null) {
        final side = fill['side'].toString();
        final price = _d(fill['price']);
        final q = _d(fill['quantity']);
        fills.add(_Fill(ts, side, price));
        if (side == 'buy') {
          entry = qty + q > 0 ? (entry * qty + price * q) / (qty + q) : price;
          qty += q;
        } else {
          qty = (qty - q).clamp(0, double.infinity).toDouble();
          if (qty == 0) entry = 0;
        }
      }
      events.insert(
        0,
        _Event(
          DateTime.fromMillisecondsSinceEpoch((ts * 1000).round()),
          t['intent']?.toString() ?? 'hold',
          t['allowed'] != false,
          t['reason']?.toString() ?? '',
          fill,
        ),
      );
      if (events.length > 50) events.removeLast();
      final step = _intervalSeconds[info?['interval']] ?? 3600;
      nextTickAt = DateTime.fromMillisecondsSinceEpoch(((ts + step) * 1000).round());
    });
  }

  String _countdown() {
    final next = nextTickAt;
    if (next == null) return '—';
    final left = next.difference(DateTime.now());
    if (left.isNegative) return 'due now';
    final h = left.inHours;
    final m = left.inMinutes.remainder(60).toString().padLeft(2, '0');
    final s = left.inSeconds.remainder(60).toString().padLeft(2, '0');
    return h > 0 ? '$h:$m:$s' : '$m:$s';
  }

  bool get _streaming =>
      connected &&
      lastQuoteAt != null &&
      DateTime.now().difference(lastQuoteAt!) < const Duration(seconds: 15);

  @override
  Widget build(BuildContext context) {
    final i = info;
    final status = i?['status']?.toString() ?? '';
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.title ?? i?['name']?.toString() ?? 'Live'),
        actions: [
          if (i != null)
            Padding(
              padding: const EdgeInsets.only(right: 12),
              child: Center(child: ModeBadge(i['execution_mode'].toString())),
            ),
        ],
      ),
      body: i == null
          ? Center(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const CircularProgressIndicator(),
                  const SizedBox(height: 12),
                  Text(notice ?? (connected ? 'Loading live data…' : 'Connecting…'),
                      style: const TextStyle(color: TradeosColors.textMuted)),
                ],
              ),
            )
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                _header(i, status),
                if (notice != null)
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Text(notice!, style: const TextStyle(color: TradeosColors.warning, fontSize: 12)),
                  ),
                const SizedBox(height: 16),
                _sectionTitle('Price', trailing: '${candles.length} closed bars + live'),
                SizedBox(height: 240, child: _priceChart()),
                const SizedBox(height: 4),
                _legend(),
                const SizedBox(height: 20),
                _sectionTitle('Equity', trailing: equity.isEmpty ? null : equity.last.v.toStringAsFixed(2)),
                SizedBox(height: 140, child: _equityChart()),
                const SizedBox(height: 20),
                _sectionTitle('Decisions'),
                if (events.isEmpty)
                  Text(
                    status == 'running'
                        ? 'Waiting for the next tick (${_countdown()}). Decisions appear here as they happen.'
                        : 'The bot is $status. Start it to see decisions here.',
                    style: const TextStyle(color: TradeosColors.textMuted, fontSize: 12),
                  ),
                for (final e in events) _eventTile(e),
                const SizedBox(height: 24),
              ],
            ),
    );
  }

  Widget _header(Map<String, dynamic> i, String status) {
    final up = (mid ?? 0) >= (prevMid ?? mid ?? 0);
    final first = candles.isNotEmpty ? candles.first.v : null;
    final change = (first != null && mid != null && first > 0) ? (mid! - first) / first * 100 : null;
    final unrealised = qty > 0 && mid != null ? (mid! - entry) * qty : null;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                _LiveDot(active: _streaming),
                const SizedBox(width: 6),
                Text(_streaming ? 'LIVE' : (connected ? 'WAITING FOR PRICES' : 'RECONNECTING'),
                    style: TextStyle(
                      fontSize: 11,
                      fontWeight: FontWeight.w700,
                      color: _streaming ? TradeosColors.profit : TradeosColors.textMuted,
                    )),
                const Spacer(),
                Text('${i['symbol']} · ${i['venue']} · ${i['interval']} · $status',
                    style: const TextStyle(color: TradeosColors.textMuted, fontSize: 12)),
              ],
            ),
            const SizedBox(height: 8),
            Row(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                Text(
                  mid == null ? '—' : fmtPrice(mid),
                  style: tabular(TextStyle(
                    fontSize: 30,
                    fontWeight: FontWeight.w800,
                    color: mid == null ? null : (up ? TradeosColors.profit : TradeosColors.loss),
                  )),
                ),
                const SizedBox(width: 10),
                if (change != null)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 5),
                    child: Text('${change >= 0 ? '+' : ''}${change.toStringAsFixed(2)}% in window',
                        style: TextStyle(color: pnlColor(change), fontSize: 12)),
                  ),
              ],
            ),
            if (bid != null && ask != null)
              Text('Bid ${fmtPrice(bid)} · Ask ${fmtPrice(ask)}',
                  style: tabular(const TextStyle(color: TradeosColors.textMuted, fontSize: 12))),
            const Divider(height: 24),
            Wrap(
              spacing: 24,
              runSpacing: 8,
              children: [
                _kv('Next decision', status == 'running' ? _countdown() : '—'),
                _kv('Position', qty > 0 ? qty.toStringAsFixed(6) : 'flat'),
                if (qty > 0) _kv('Entry', fmtPrice(entry)),
                if (unrealised != null)
                  _kv('Unrealised', '${unrealised >= 0 ? '+' : ''}${unrealised.toStringAsFixed(2)}',
                      color: pnlColor(unrealised)),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _kv(String k, String v, {Color? color}) => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(k, style: const TextStyle(color: TradeosColors.textMuted, fontSize: 11)),
          Text(v, style: tabular(TextStyle(fontWeight: FontWeight.w700, color: color))),
        ],
      );

  Widget _sectionTitle(String t, {String? trailing}) => Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: Row(
          children: [
            Text(t, style: const TextStyle(fontWeight: FontWeight.w700)),
            const Spacer(),
            if (trailing != null)
              Text(trailing, style: const TextStyle(color: TradeosColors.textMuted, fontSize: 11)),
          ],
        ),
      );

  Widget _legend() => const Wrap(
        spacing: 16,
        children: [
          _LegendDot(color: TradeosColors.accent, label: 'Price'),
          _LegendDot(color: TradeosColors.profit, label: 'Buy'),
          _LegendDot(color: TradeosColors.loss, label: 'Sell'),
          _LegendDot(color: TradeosColors.warning, label: 'Avg entry'),
        ],
      );

  Widget _priceChart() {
    final series = [...candles, ...live.where((p) => candles.isEmpty || p.t > candles.last.t)];
    if (series.length < 2) {
      return const Center(
        child: Text('Waiting for price data…', style: TextStyle(color: TradeosColors.textMuted, fontSize: 12)),
      );
    }
    final t0 = series.first.t;
    double x(double t) => (t - t0) / 60; // minutes from the left edge
    final inRange = fills.where((f) => f.t >= t0).toList();
    final values = series.map((p) => p.v).toList()..addAll(inRange.map((f) => f.price));
    if (entry > 0) values.add(entry);
    final minY = values.reduce((a, b) => a < b ? a : b);
    final maxY = values.reduce((a, b) => a > b ? a : b);
    final pad = (maxY - minY) == 0 ? maxY * 0.001 + 1 : (maxY - minY) * 0.08;

    LineChartBarData markers(String side, Color color) => LineChartBarData(
          spots: [for (final f in inRange.where((f) => f.side == side)) FlSpot(x(f.t), f.price)],
          barWidth: 0,
          color: Colors.transparent,
          dotData: FlDotData(
            show: true,
            getDotPainter: (spot, percent, bar, index) => FlDotCirclePainter(
              radius: 5,
              color: color,
              strokeWidth: 2,
              strokeColor: TradeosColors.surface,
            ),
          ),
        );

    return LineChart(
      LineChartData(
        minY: minY - pad,
        maxY: maxY + pad,
        gridData: const FlGridData(show: false),
        borderData: FlBorderData(show: false),
        titlesData: const FlTitlesData(
          topTitles: AxisTitles(sideTitles: SideTitles(showTitles: false)),
          rightTitles: AxisTitles(sideTitles: SideTitles(showTitles: false)),
          bottomTitles: AxisTitles(sideTitles: SideTitles(showTitles: false)),
          leftTitles: AxisTitles(sideTitles: SideTitles(showTitles: true, reservedSize: 72, getTitlesWidget: priceAxisLabel)),
        ),
        extraLinesData: ExtraLinesData(horizontalLines: [
          if (entry > 0 && qty > 0)
            HorizontalLine(y: entry, color: TradeosColors.warning, strokeWidth: 1, dashArray: [6, 4]),
        ]),
        lineTouchData: const LineTouchData(enabled: false),
        lineBarsData: [
          LineChartBarData(
            spots: [for (final p in series) FlSpot(x(p.t), p.v)],
            color: TradeosColors.accent,
            barWidth: 2,
            dotData: const FlDotData(show: false),
            belowBarData: BarAreaData(show: true, color: TradeosColors.accent.withOpacity(0.06)),
          ),
          markers('buy', TradeosColors.profit),
          markers('sell', TradeosColors.loss),
        ],
      ),
      duration: Duration.zero,
    );
  }

  Widget _equityChart() {
    if (equity.length < 2) {
      return const Center(
        child: Text('Equity appears after the first ticks.',
            style: TextStyle(color: TradeosColors.textMuted, fontSize: 12)),
      );
    }
    final t0 = equity.first.t;
    final up = equity.last.v >= equity.first.v;
    return LineChart(
      LineChartData(
        gridData: const FlGridData(show: false),
        borderData: FlBorderData(show: false),
        titlesData: const FlTitlesData(
          topTitles: AxisTitles(sideTitles: SideTitles(showTitles: false)),
          rightTitles: AxisTitles(sideTitles: SideTitles(showTitles: false)),
          bottomTitles: AxisTitles(sideTitles: SideTitles(showTitles: false)),
          leftTitles: AxisTitles(sideTitles: SideTitles(showTitles: true, reservedSize: 72, getTitlesWidget: priceAxisLabel)),
        ),
        lineTouchData: const LineTouchData(enabled: false),
        lineBarsData: [
          LineChartBarData(
            spots: [for (final p in equity) FlSpot((p.t - t0) / 60, p.v)],
            color: up ? TradeosColors.profit : TradeosColors.loss,
            barWidth: 2,
            dotData: const FlDotData(show: false),
          ),
        ],
      ),
      duration: Duration.zero,
    );
  }

  Widget _eventTile(_Event e) {
    final color = e.fill != null
        ? (e.fill!['side'] == 'buy' ? TradeosColors.profit : TradeosColors.loss)
        : (e.allowed ? TradeosColors.textMuted : TradeosColors.warning);
    final label = e.fill != null
        ? '${e.fill!['side'].toString().toUpperCase()} ${e.fill!['quantity']} @ ${fmtPrice(e.fill!['price'])}'
        : (e.allowed ? e.intent.replaceAll('_', ' ').toUpperCase() : 'BLOCKED BY RISK');
    final time = '${e.at.hour.toString().padLeft(2, '0')}:${e.at.minute.toString().padLeft(2, '0')}'
        ':${e.at.second.toString().padLeft(2, '0')}';
    return Card(
      margin: const EdgeInsets.only(bottom: 6),
      child: ListTile(
        dense: true,
        leading: Icon(
          e.fill != null ? Icons.swap_vert : (e.allowed ? Icons.schedule : Icons.block),
          color: color,
        ),
        title: Text(label, style: TextStyle(color: color, fontWeight: FontWeight.w700, fontSize: 13)),
        subtitle: Text(e.reason, style: const TextStyle(fontSize: 12, color: TradeosColors.textMuted)),
        trailing: Text(time, style: tabular(const TextStyle(fontSize: 11, color: TradeosColors.textMuted))),
      ),
    );
  }
}

class _LiveDot extends StatefulWidget {
  const _LiveDot({required this.active});

  final bool active;

  @override
  State<_LiveDot> createState() => _LiveDotState();
}

class _LiveDotState extends State<_LiveDot> with SingleTickerProviderStateMixin {
  late final AnimationController _c =
      AnimationController(vsync: this, duration: const Duration(milliseconds: 1200))..repeat(reverse: true);

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final color = widget.active ? TradeosColors.profit : TradeosColors.textMuted;
    return FadeTransition(
      opacity: widget.active ? Tween(begin: 0.35, end: 1.0).animate(_c) : const AlwaysStoppedAnimation<double>(1.0),
      child: Container(width: 8, height: 8, decoration: BoxDecoration(color: color, shape: BoxShape.circle)),
    );
  }
}

class _LegendDot extends StatelessWidget {
  const _LegendDot({required this.color, required this.label});

  final Color color;
  final String label;

  @override
  Widget build(BuildContext context) => Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(width: 8, height: 8, decoration: BoxDecoration(color: color, shape: BoxShape.circle)),
          const SizedBox(width: 4),
          Text(label, style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
        ],
      );
}
