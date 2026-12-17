import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import '../theme/format.dart';

/// Account-wide limits across every bot, plus the kill switch.
class RiskGuardScreen extends StatefulWidget {
  const RiskGuardScreen({super.key});

  @override
  State<RiskGuardScreen> createState() => _RiskGuardScreenState();
}

class _RiskGuardScreenState extends State<RiskGuardScreen> {
  Map<String, dynamic>? g;
  List<Map<String, dynamic>> events = [];
  String? error;
  bool busy = false;
  final _lossPct = TextEditingController();
  final _lossUsd = TextEditingController();
  final _exposure = TextEditingController();
  final _maxBots = TextEditingController();

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _lossPct.dispose();
    _lossUsd.dispose();
    _exposure.dispose();
    _maxBots.dispose();
    super.dispose();
  }

  void _fill(Map<String, dynamic> d) {
    String v(dynamic x) => x == null ? '' : '$x';
    _lossPct.text = v(d['daily_loss_limit_pct']);
    _lossUsd.text = v(d['daily_loss_limit_usd']);
    _exposure.text = v(d['max_exposure_usd']);
    _maxBots.text = v(d['max_running_bots']);
  }

  Future<void> _load() async {
    try {
      final p = context.read<PortfolioState>();
      final d = await p.riskGuard();
      try {
        final ev = await p.api.get('/api/v1/watchlist/events/?days=45');
        events = (ev as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();
      } catch (_) {}
      if (!mounted) return;
      _fill(d);
      setState(() {
        g = d;
        error = null;
      });
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    }
  }

  Future<void> _patch(Map<String, dynamic> body, {String? done}) async {
    final messenger = ScaffoldMessenger.of(context);
    setState(() => busy = true);
    try {
      final d = await context.read<PortfolioState>().updateRiskGuard(body);
      if (!mounted) return;
      _fill(d);
      setState(() => g = d);
      if (done != null) messenger.showSnackBar(SnackBar(content: Text(done)));
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.toString())));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> _save() => _patch({
        'daily_loss_limit_pct': _lossPct.text.trim().isEmpty ? null : _lossPct.text.trim(),
        'daily_loss_limit_usd': _lossUsd.text.trim().isEmpty ? null : _lossUsd.text.trim(),
        'max_exposure_usd': _exposure.text.trim().isEmpty ? null : _exposure.text.trim(),
        'max_running_bots': _maxBots.text.trim().isEmpty ? null : _maxBots.text.trim(),
      }, done: 'Limits saved.');

  Future<void> _kill() async {
    var flatten = false;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: const Text('Kill switch'),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            const Text('Stop every bot now. Nothing can start or enter a trade until you release it.'),
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              value: flatten,
              onChanged: (v) => setLocal(() => flatten = v == true),
              title: const Text('Also close all open positions at market'),
            ),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(
              style: FilledButton.styleFrom(backgroundColor: TradeosColors.loss),
              onPressed: () => Navigator.pop(ctx, true),
              child: const Text('Stop everything'),
            ),
          ],
        ),
      ),
    );
    if (ok != true || !mounted) return;
    final messenger = ScaffoldMessenger.of(context);
    try {
      final r = await context.read<PortfolioState>().killSwitch(flatten: flatten);
      messenger.showSnackBar(SnackBar(content: Text('Stopped ${r['stopped']} bot(s).')));
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.toString())));
    }
    await _load();
  }

  Future<void> _release() async {
    final messenger = ScaffoldMessenger.of(context);
    try {
      final d = await context.read<PortfolioState>().releaseKillSwitch();
      if (mounted) setState(() => g = d);
      messenger.showSnackBar(const SnackBar(content: Text('Kill switch released. Start bots when ready.')));
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.toString())));
    }
  }

  Widget _field(TextEditingController c, String label, String hint, {bool whole = false}) => Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: TextField(
          controller: c,
          keyboardType: TextInputType.numberWithOptions(decimal: !whole),
          decoration: InputDecoration(labelText: label, helperText: hint, helperMaxLines: 2),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final d = g;
    if (d == null) {
      return Scaffold(
        appBar: AppBar(title: const Text('Risk guard')),
        body: Center(child: error != null ? Text(error!) : const CircularProgressIndicator()),
      );
    }
    final today = Map<String, dynamic>.from((d['today'] as Map?) ?? {});
    final pnl = double.tryParse('${today['pnl']}') ?? 0;
    final locked = d['locked'] == true;
    final kill = d['kill_switch'] == true;
    return Scaffold(
      appBar: AppBar(title: const Text('Risk guard')),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(padding: const EdgeInsets.all(16), children: [
          if (locked)
            Card(
              color: TradeosColors.loss.withOpacity(0.12),
              child: ListTile(
                leading: const Icon(Icons.block, color: TradeosColors.loss),
                title: Text(kill ? 'Kill switch is on' : 'Daily limit hit'),
                subtitle: Text(kill
                    ? 'Bots are stopped and can\'t start or enter trades.'
                    : '${d['trip_reason']}. New entries blocked until midnight; exits still run.'),
                trailing: kill ? FilledButton(onPressed: _release, child: const Text('Release')) : null,
              ),
            ),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                const Text('Today', style: TextStyle(color: TradeosColors.textMuted)),
                const SizedBox(height: 4),
                Text(
                  '${pnl >= 0 ? '+' : ''}${fmtAmount(today['pnl'])} (${today['pnl_pct']}%)',
                  style: tabular(TextStyle(
                    fontSize: 24,
                    fontWeight: FontWeight.w800,
                    color: pnl >= 0 ? TradeosColors.profit : TradeosColors.loss,
                  )),
                ),
                const SizedBox(height: 4),
                Text('Exposure ${d['exposure']} · ${d['running_bots']} bot(s) running',
                    style: tabular(const TextStyle(fontSize: 12, color: TradeosColors.textMuted))),
              ]),
            ),
          ),
          const SizedBox(height: 8),
          SwitchListTile(
            title: const Text('Guard on'),
            value: d['enabled'] == true,
            onChanged: busy ? null : (v) => _patch({'enabled': v}),
          ),
          SegmentedButton<String>(
            segments: const [
              ButtonSegment(value: 'live', label: Text('Live bots')),
              ButtonSegment(value: 'all', label: Text('Live + demo')),
            ],
            selected: {'${d['scope']}'},
            onSelectionChanged: busy ? null : (s) => _patch({'scope': s.first}),
          ),
          const SizedBox(height: 16),
          _field(_lossPct, 'Daily loss limit (%)', 'Of start-of-day equity across these bots'),
          _field(_lossUsd, 'Daily loss limit (USD)', 'Whichever limit is hit first trips the guard'),
          _field(_exposure, 'Max total exposure (USD)', 'Open position value across all bots'),
          _field(_maxBots, 'Max running bots', 'Leave blank for no limit', whole: true),
          const SizedBox(height: 4),
          const Text('When the daily limit is hit', style: TextStyle(fontWeight: FontWeight.w600)),
          RadioListTile<String>(
            value: 'block_entries',
            groupValue: '${d['on_trip']}',
            onChanged: busy ? null : (v) => _patch({'on_trip': v}),
            title: const Text('Block new entries'),
            subtitle: const Text('Open trades keep their stop-loss and take-profit'),
          ),
          RadioListTile<String>(
            value: 'flatten',
            groupValue: '${d['on_trip']}',
            onChanged: busy ? null : (v) => _patch({'on_trip': v}),
            title: const Text('Close everything and stop the bots'),
          ),
          const SizedBox(height: 8),
          FilledButton(onPressed: busy ? null : _save, child: const Text('Save limits')),
          const SizedBox(height: 24),
          const Text('Upcoming market events', style: TextStyle(fontWeight: FontWeight.w600)),
          const Text(
            'Bots with "Pause around big news" take no new trades around these.',
            style: TextStyle(fontSize: 12, color: TradeosColors.textMuted),
          ),
          if (events.isEmpty)
            const Text('None in the next 45 days.', style: TextStyle(fontSize: 12)),
          for (final e in events.take(8))
            ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              leading: Text(e['region'] == 'ZA' ? 'ZA' : e['region'] == 'US' ? 'US' : '🌐',
                  style: const TextStyle(fontWeight: FontWeight.w700)),
              title: Text('${e['title']}', style: const TextStyle(fontSize: 13)),
              subtitle: Text(
                DateTime.tryParse('${e['at']}')?.toLocal().toString().substring(0, 16) ?? '${e['at']}',
                style: const TextStyle(fontSize: 12),
              ),
            ),
          const SizedBox(height: 24),
          OutlinedButton.icon(
            style: OutlinedButton.styleFrom(foregroundColor: TradeosColors.loss),
            onPressed: kill ? null : _kill,
            icon: const Icon(Icons.power_settings_new),
            label: const Text('Kill switch: stop all my bots'),
          ),
        ]),
      ),
    );
  }
}
