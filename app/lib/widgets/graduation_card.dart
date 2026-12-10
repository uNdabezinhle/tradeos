import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/api_client.dart';
import '../services/portfolio_state.dart';
import '../theme/tokens.dart';

/// Demo → real-account graduation: checklist, promotion and live probation.
class GraduationCard extends StatefulWidget {
  const GraduationCard({super.key, required this.botId, required this.onChanged});

  final String botId;
  final Future<void> Function() onChanged;

  @override
  State<GraduationCard> createState() => _GraduationCardState();
}

class _GraduationCardState extends State<GraduationCard> {
  Map<String, dynamic>? data;
  String? error;
  bool busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await context.read<PortfolioState>().graduation(widget.botId);
      if (mounted) setState(() => data = d);
    } catch (e) {
      if (mounted) setState(() => error = e is ApiException ? e.message : e.toString());
    }
  }

  Future<void> _promote() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Move to your real account?'),
        content: const Text(
          'This bot passed every demo check, but past results do not guarantee profit. '
          'It will trade real money on your exchange account and can lose it. It starts '
          'paused, and is sent back to demo automatically if it falls too far after promotion.',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('I understand, go live'),
          ),
        ],
      ),
    );
    if (ok != true) return;
    await _act(() => context.read<PortfolioState>().promoteBot(widget.botId));
  }

  Future<void> _demote() =>
      _act(() => context.read<PortfolioState>().demoteBot(widget.botId));

  Future<void> _act(Future<void> Function() f) async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await f();
      await widget.onChanged();
      await _load();
    } catch (e) {
      if (mounted) setState(() => error = e is ApiException ? e.message : e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final d = data;
    final live = d?['execution_mode'] == 'live';
    final checks = ((d?['checks'] as List?) ?? [])
        .map((e) => Map<String, dynamic>.from(e as Map))
        .toList();
    final blockers = ((d?['blockers'] as List?) ?? []).map((e) => '$e').toList();
    final passed = d?['passed'] ?? 0;
    final total = d?['total'] ?? 0;

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(live ? Icons.account_balance : Icons.school,
                    size: 18, color: live ? TradeosColors.liveMode : TradeosColors.accent),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    live ? 'Live — on probation' : 'Demo wallet · graduation $passed/$total',
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 6),
            if (d == null && error == null) const LinearProgressIndicator(),
            if (d != null && !live) ...[
              const Text(
                'Trades with simulated money until its record earns a move to your real account.',
                style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
              ),
              const SizedBox(height: 8),
              LinearProgressIndicator(
                value: total == 0 ? 0 : passed / total,
                color: TradeosColors.profit,
                backgroundColor: TradeosColors.surfaceAlt,
              ),
              const SizedBox(height: 8),
              for (final c in checks)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 3),
                  child: Row(
                    children: [
                      Icon(c['passed'] == true ? Icons.check_circle : Icons.radio_button_unchecked,
                          size: 16,
                          color: c['passed'] == true
                              ? TradeosColors.profit
                              : TradeosColors.textMuted),
                      const SizedBox(width: 8),
                      Expanded(child: Text('${c['label']}', style: const TextStyle(fontSize: 13))),
                      Text('${c['actual']}',
                          style: tabular(const TextStyle(
                              fontSize: 12, color: TradeosColors.textMuted))),
                    ],
                  ),
                ),
              if (d['demotion_reason'] != null)
                Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: Text('Sent back to demo: ${d['demotion_reason']}',
                      style: const TextStyle(color: TradeosColors.warning, fontSize: 12)),
                ),
              for (final b in blockers)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text('• $b',
                      style: const TextStyle(color: TradeosColors.warning, fontSize: 12)),
                ),
              const SizedBox(height: 10),
              if (d['eligible'] == true)
                ElevatedButton.icon(
                  onPressed: busy || d['can_promote'] != true ? null : _promote,
                  icon: const Icon(Icons.trending_up),
                  label: const Text('Move to real account'),
                ),
            ],
            if (d != null && live) ...[
              Text(
                'Trading your real account. If it falls more than '
                '${d['live_max_drawdown_pct']}% from its best since going live, it is closed '
                'out and sent back to demo automatically.',
                style: const TextStyle(color: TradeosColors.textMuted, fontSize: 12),
              ),
              const SizedBox(height: 8),
              OutlinedButton.icon(
                onPressed: busy ? null : _demote,
                icon: const Icon(Icons.undo),
                label: const Text('Move back to demo'),
              ),
            ],
            if (d != null)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text('${d['disclaimer']}',
                    style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
              ),
            if (error != null)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(error!, style: const TextStyle(color: TradeosColors.loss, fontSize: 12)),
              ),
          ],
        ),
      ),
    );
  }
}
