import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../services/auth_state.dart';
import '../../theme/tokens.dart';
import '../account_screen.dart';
import 'api_keys_screen.dart';
import 'security_screen.dart';

/// Live trading: a checklist of what's done and what still blocks it,
/// instead of a button that fails.
class LiveTradingScreen extends StatefulWidget {
  const LiveTradingScreen({super.key});

  @override
  State<LiveTradingScreen> createState() => _LiveTradingScreenState();
}

class _LiveTradingScreenState extends State<LiveTradingScreen> {
  Map<String, dynamic>? status;
  bool busy = false;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await context.read<AuthState>().api.get('/api/v1/auth/live/status/');
      if (mounted) setState(() => status = Map<String, dynamic>.from(d as Map));
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    }
  }

  Future<void> _acknowledge() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Live trading risk'),
        content: const Text(
          'Live bots place real orders with your money. They can lose money, including '
          'quickly. TRADΞOS doesn\'t guarantee returns, and past results (including backtests '
          'and paper bots) don\'t predict future ones.',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('I understand'),
          ),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final auth = context.read<AuthState>();
      final data = await auth.api.post(
        '/api/v1/auth/live/enable/',
        body: {'acknowledge_live_risk': true},
      );
      if (data is Map) auth.setUser(Map<String, dynamic>.from(data));
      await _load();
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  void _fix(String key) {
    final auth = context.read<AuthState>();
    Widget? screen;
    if (key == 'two_factor') {
      screen = auth.isKeycloakSession ? const AccountScreen() : const SecurityScreen();
    } else if (key == 'trade_key') {
      screen = const ApiKeysScreen();
    }
    if (screen == null) return;
    Navigator.of(context)
        .push(MaterialPageRoute(builder: (_) => screen!))
        .then((_) => _load());
  }

  @override
  Widget build(BuildContext context) {
    const muted = TextStyle(color: TradeosColors.textMuted, fontSize: 12);
    final s = status;
    final items = (s?['items'] as List? ?? []).map((e) => Map<String, dynamic>.from(e as Map));
    final ready = s?['ready'] == true;

    return Scaffold(
      appBar: AppBar(title: const Text('Live trading')),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            if (s == null && error == null)
              const Center(child: Padding(
                padding: EdgeInsets.all(24), child: CircularProgressIndicator())),
            if (s != null) ...[
              Card(
                color: ready ? TradeosColors.profit.withOpacity(0.12) : TradeosColors.surfaceAlt,
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Row(children: [
                    Icon(ready ? Icons.check_circle : Icons.lock_outline,
                        color: ready ? TradeosColors.profit : TradeosColors.textMuted),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Text(
                        ready
                            ? 'Ready. You can switch a bot to live in its settings.'
                            : 'Not available yet. Bots run on paper or shadow, with no real money.',
                      ),
                    ),
                  ]),
                ),
              ),
              const SizedBox(height: 12),
              Card(
                child: Column(children: [
                  for (final i in items)
                    ListTile(
                      leading: Icon(
                        i['done'] == true ? Icons.check_circle : Icons.radio_button_unchecked,
                        color: i['done'] == true ? TradeosColors.profit : TradeosColors.textMuted,
                      ),
                      title: Text('${i['label']}'),
                      subtitle: i['done'] == true ? null : Text('${i['hint']}', style: muted),
                      trailing: i['done'] != true &&
                              (i['key'] == 'two_factor' || i['key'] == 'trade_key')
                          ? const Icon(Icons.chevron_right)
                          : null,
                      onTap: i['done'] != true ? () => _fix('${i['key']}') : null,
                    ),
                ]),
              ),
              if (s['can_acknowledge'] == true) ...[
                const SizedBox(height: 16),
                FilledButton(
                  onPressed: busy ? null : _acknowledge,
                  child: const Text('Read and accept the risk notice'),
                ),
              ],
              if (s['testnet'] == true) ...[
                const SizedBox(height: 12),
                const Text('This server uses the Binance testnet: even "live" orders would go '
                    'to test funds.', style: muted),
              ],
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
