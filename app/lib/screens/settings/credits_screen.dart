import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../services/auth_state.dart';
import '../../theme/tokens.dart';
import '../../widgets/paystack_checkout.dart';

/// Backtest credits and add-ons (extra bot slots, fast bots).
class CreditsScreen extends StatefulWidget {
  const CreditsScreen({super.key});

  @override
  State<CreditsScreen> createState() => _CreditsScreenState();
}

class _CreditsScreenState extends State<CreditsScreen> {
  Map<String, dynamic>? data;
  bool busy = false;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await context.read<AuthState>().api.get('/api/v1/billing/catalog/');
      if (mounted) setState(() => data = Map<String, dynamic>.from(d as Map));
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    }
  }

  Future<void> _buy(Map<String, dynamic> body, String label) async {
    final api = context.read<AuthState>().api;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final r = Map<String, dynamic>.from(
          await api.post('/api/v1/billing/purchases/', body: body) as Map);
      if (!mounted) return;
      final ok = await payWithPaystack(
        context,
        url: '${r['authorization_url']}',
        description: label,
        sandbox: r['sandbox'] == true,
        verify: () async {
          await api.post('/api/v1/billing/purchases/${r['reference']}/verify/');
        },
      );
      await _load();
      if (ok && mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text('$label is active.')));
      }
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  double _ratio(dynamic used, dynamic total) {
    final u = (used is num) ? used.toDouble() : 0.0;
    final t = (total is num) ? total.toDouble() : 0.0;
    return t <= 0 ? 0 : (u / t).clamp(0.0, 1.0);
  }

  String _date(dynamic iso) {
    final t = DateTime.tryParse('${iso ?? ''}')?.toLocal();
    if (t == null) return '—';
    String two(int n) => n.toString().padLeft(2, '0');
    return '${t.year}-${two(t.month)}-${two(t.day)}';
  }

  @override
  Widget build(BuildContext context) {
    const muted = TextStyle(color: TradeosColors.textMuted, fontSize: 12);
    final d = data;
    if (d == null) {
      return Scaffold(
        appBar: AppBar(title: const Text('Credits & add-ons')),
        body: Center(
          child: error != null
              ? Text(error!, style: const TextStyle(color: TradeosColors.loss))
              : const CircularProgressIndicator(),
        ),
      );
    }
    final usage = Map<String, dynamic>.from(d['usage'] as Map);
    final off = d['mode'] == 'off';
    final costs = Map<String, dynamic>.from(usage['costs'] as Map? ?? {});
    final packs = (d['credit_packs'] as List).map((e) => Map<String, dynamic>.from(e as Map));
    final addons = (d['addons'] as List).map((e) => Map<String, dynamic>.from(e as Map));
    final active = (d['active_addons'] as List).map((e) => Map<String, dynamic>.from(e as Map));
    final allowance = usage['allowance'];

    return Scaffold(
      appBar: AppBar(title: const Text('Credits & add-ons')),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            if (off)
              const Card(
                child: Padding(
                  padding: EdgeInsets.all(14),
                  child: Text('Payments aren\'t switched on yet, so backtests are unlimited and '
                      'nothing can be bought for now.', style: muted),
                ),
              ),
            if (d['mode'] == 'sandbox')
              const Padding(
                padding: EdgeInsets.only(bottom: 8),
                child: Text('Test mode: Paystack test cards only. No real money moves.',
                    style: TextStyle(color: TradeosColors.warning, fontSize: 12)),
              ),
            const Text('Backtest credits', style: TextStyle(fontWeight: FontWeight.w700)),
            const SizedBox(height: 8),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(14),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(
                    allowance == null
                        ? 'Unlimited backtests on your plan.'
                        : 'This month: ${usage['used']} of $allowance free units used',
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                  if (allowance != null) ...[
                    const SizedBox(height: 8),
                    LinearProgressIndicator(value: _ratio(usage['used'], allowance)),
                  ],
                  const SizedBox(height: 8),
                  Text('Credits: ${usage['credits']}',
                      style: const TextStyle(fontWeight: FontWeight.w600)),
                  const SizedBox(height: 4),
                  Text(
                    'Costs: backtest ${costs['backtest']}, grid ${costs['grid']}, '
                    'optimizer ${costs['optimize']}, walk-forward ${costs['walk_forward']}. '
                    'Free units reset on the 1st; credits never expire.',
                    style: muted,
                  ),
                ]),
              ),
            ),
            for (final p in packs)
              Card(
                child: ListTile(
                  title: Text('${p['label']}'),
                  subtitle: Text('R${p['price_zar']}', style: muted),
                  trailing: FilledButton(
                    onPressed: busy || off
                        ? null
                        : () => _buy({'kind': 'credits', 'pack': p['key']}, '${p['label']}'),
                    child: const Text('Buy'),
                  ),
                ),
              ),
            const SizedBox(height: 20),
            Text('Add-ons (${d['addon_days']} days each)',
                style: const TextStyle(fontWeight: FontWeight.w700)),
            const SizedBox(height: 8),
            for (final a in addons)
              Card(
                child: ListTile(
                  title: Text('${a['label']} · R${a['price_zar']}'),
                  subtitle: Text(
                    a['key'] == 'fast_bots' && d['fast_bots'] == true
                        ? 'Active on your account.'
                        : '${a['detail']}',
                    style: muted,
                  ),
                  trailing: a['key'] == 'fast_bots' && d['fast_bots'] == true &&
                          !active.any((x) => x['kind'] == 'fast_bots')
                      ? const Text('Included', style: TextStyle(color: TradeosColors.profit))
                      : FilledButton(
                          onPressed: busy || off
                              ? null
                              : () => _buy({'kind': a['key'], 'quantity': 1}, '${a['label']}'),
                          child: Text(active.any((x) => x['kind'] == a['key']) &&
                                  a['key'] == 'fast_bots'
                              ? 'Extend'
                              : 'Buy'),
                        ),
                ),
              ),
            if (active.isNotEmpty) ...[
              const SizedBox(height: 12),
              const Text('Active add-ons', style: TextStyle(fontWeight: FontWeight.w600)),
              for (final a in active)
                ListTile(
                  dense: true,
                  leading: const Icon(Icons.check_circle, color: TradeosColors.profit, size: 20),
                  title: Text(a['kind'] == 'extra_bots'
                      ? '${a['quantity']} extra bot slot(s)'
                      : 'Fast bots'),
                  trailing: Text('until ${_date(a['expires_at'])}', style: muted),
                ),
            ],
            if (error != null) ...[
              const SizedBox(height: 12),
              Text(error!, style: const TextStyle(color: TradeosColors.loss)),
            ],
          ],
        ),
      ),
    );
  }
}
