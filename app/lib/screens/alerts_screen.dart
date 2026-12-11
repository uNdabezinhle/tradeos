import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../services/portfolio_state.dart';
import '../services/push_service.dart';
import '../theme/tokens.dart';
import 'watchlist_screen.dart';

IconData _iconFor(String kind) {
  switch (kind) {
    case 'fill':
      return Icons.swap_horiz;
    case 'risk_exit':
      return Icons.shield_outlined;
    case 'bot_error':
      return Icons.error_outline;
    case 'demotion':
      return Icons.south;
    case 'risk_guard':
      return Icons.gpp_maybe_outlined;
    case 'payout':
      return Icons.payments_outlined;
    case 'wallet':
      return Icons.account_balance_wallet_outlined;
    default:
      return Icons.notifications_outlined;
  }
}

/// Inbox of alerts.
class AlertsScreen extends StatefulWidget {
  const AlertsScreen({super.key});

  @override
  State<AlertsScreen> createState() => _AlertsScreenState();
}

class _AlertsScreenState extends State<AlertsScreen> {
  List<Map<String, dynamic>> items = [];
  bool loading = true;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final r = await context.read<PortfolioState>().alerts();
      if (!mounted) return;
      setState(() {
        items = ((r['results'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
        loading = false;
        error = null;
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          error = e.toString();
          loading = false;
        });
      }
    }
  }

  Future<void> _readAll() async {
    await context.read<PortfolioState>().markAlertsRead();
    await _load();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Alerts'),
        actions: [
          IconButton(
            tooltip: 'Watchlist alerts',
            onPressed: () => Navigator.of(context).push(
              MaterialPageRoute(builder: (_) => const WatchlistScreen()),
            ),
            icon: const Icon(Icons.visibility_outlined),
          ),
          IconButton(tooltip: 'Mark all read', onPressed: _readAll, icon: const Icon(Icons.done_all)),
          IconButton(
            tooltip: 'Alert settings',
            onPressed: () => Navigator.of(context).push(
              MaterialPageRoute(builder: (_) => const AlertSettingsScreen()),
            ),
            icon: const Icon(Icons.tune),
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(children: [
          if (loading) const LinearProgressIndicator(),
          if (error != null)
            Padding(
              padding: const EdgeInsets.all(16),
              child: Text(error!, style: const TextStyle(color: TradeosColors.loss)),
            ),
          if (!loading && items.isEmpty)
            const Padding(
              padding: EdgeInsets.all(32),
              child: Center(
                child: Text('No alerts yet.', style: TextStyle(color: TradeosColors.textMuted)),
              ),
            ),
          for (final n in items)
            ListTile(
              leading: Icon(_iconFor('${n['kind']}'),
                  color: n['read_at'] == null ? TradeosColors.profit : TradeosColors.textMuted),
              title: Text(
                '${n['title']}',
                style: TextStyle(fontWeight: n['read_at'] == null ? FontWeight.w700 : FontWeight.w400),
              ),
              subtitle: Text(
                '${n['body']}\n${'${n['created_at']}'.replaceFirst('T', ' ').split('.').first}',
                style: const TextStyle(fontSize: 12),
              ),
              isThreeLine: true,
              onTap: n['read_at'] == null
                  ? () async {
                      await context.read<PortfolioState>().markAlertsRead(['${n['id']}']);
                      await _load();
                    }
                  : null,
            ),
        ]),
      ),
    );
  }
}

/// Channels (email, Telegram) and which events go to each.
class AlertSettingsScreen extends StatefulWidget {
  const AlertSettingsScreen({super.key});

  @override
  State<AlertSettingsScreen> createState() => _AlertSettingsScreenState();
}

class _AlertSettingsScreenState extends State<AlertSettingsScreen> {
  Map<String, dynamic>? prefs;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final p = await context.read<PortfolioState>().alertPrefs();
      if (mounted) setState(() => prefs = p);
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    }
  }

  Future<void> _patch(Map<String, dynamic> body) async {
    final messenger = ScaffoldMessenger.of(context);
    try {
      final p = await context.read<PortfolioState>().updateAlertPrefs(body);
      if (mounted) setState(() => prefs = p);
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.toString())));
    }
  }

  Future<void> _linkTelegram() async {
    final messenger = ScaffoldMessenger.of(context);
    try {
      final r = await context.read<PortfolioState>().linkTelegram();
      final url = '${r['url']}';
      if (r['configured'] == true && url.isNotEmpty) {
        await launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication);
        messenger.showSnackBar(const SnackBar(
          content: Text('Press Start in Telegram, then come back and pull to refresh.'),
        ));
      } else {
        messenger.showSnackBar(const SnackBar(
          content: Text('Telegram alerts aren\'t set up on this server yet.'),
        ));
      }
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.toString())));
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = prefs;
    final kinds = ((p?['kinds'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    final effective = Map<String, dynamic>.from((p?['effective'] as Map?) ?? {});
    final linked = p?['telegram_linked'] == true;

    Widget events(String channel, bool enabled) => Column(children: [
          for (final k in kinds)
            CheckboxListTile(
              dense: true,
              contentPadding: const EdgeInsets.only(left: 16),
              title: Text('${k['label']}', style: const TextStyle(fontSize: 13)),
              value: (effective[channel] as Map?)?[k['key']] == true,
              onChanged: enabled
                  ? (v) => _patch({
                        'events': {
                          channel: {'${k['key']}': v == true},
                        },
                      })
                  : null,
            ),
        ]);

    return Scaffold(
      appBar: AppBar(title: const Text('Alert settings')),
      body: p == null
          ? Center(child: error != null ? Text(error!) : const CircularProgressIndicator())
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(padding: const EdgeInsets.all(16), children: [
                const Text(
                  'Every alert appears in your in-app inbox. Choose where else it goes.',
                  style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
                ),
                const SizedBox(height: 12),
                Card(
                  child: Column(children: [
                    SwitchListTile(
                      title: const Text('Email'),
                      value: p['email_enabled'] == true,
                      onChanged: (v) => _patch({'email_enabled': v}),
                    ),
                    if (p['email_enabled'] == true) events('email', true),
                  ]),
                ),
                const SizedBox(height: 12),
                Card(
                  child: Column(children: [
                    SwitchListTile(
                      title: const Text('Push to this phone / browser'),
                      subtitle: Text(
                        PushService.available
                            ? '${p['push_devices']} device(s) registered'
                            : 'Not set up in this build of the app',
                        style: const TextStyle(fontSize: 12),
                      ),
                      value: p['push_enabled'] == true,
                      onChanged: (v) async {
                        if (v) await PushService.register(context.read<PortfolioState>().api);
                        await _patch({'push_enabled': v});
                      },
                    ),
                    if (p['push_enabled'] == true && PushService.available) events('push', true),
                  ]),
                ),
                const SizedBox(height: 12),
                Card(
                  child: Column(children: [
                    if (linked)
                      SwitchListTile(
                        title: const Text('Telegram'),
                        subtitle: const Text('Linked', style: TextStyle(fontSize: 12)),
                        value: p['telegram_enabled'] == true,
                        onChanged: (v) => _patch({'telegram_enabled': v}),
                      )
                    else
                      ListTile(
                        title: const Text('Telegram'),
                        subtitle: const Text('Get alerts from the TRADΞOS Telegram bot',
                            style: TextStyle(fontSize: 12)),
                        trailing: FilledButton(onPressed: _linkTelegram, child: const Text('Link')),
                      ),
                    if (linked && p['telegram_enabled'] == true) events('telegram', true),
                    if (linked)
                      TextButton(
                        onPressed: () async {
                          await context.read<PortfolioState>().unlinkTelegram();
                          await _load();
                        },
                        child: const Text('Unlink Telegram'),
                      ),
                  ]),
                ),
                const SizedBox(height: 12),
                OutlinedButton.icon(
                  onPressed: () async {
                    final messenger = ScaffoldMessenger.of(context);
                    try {
                      await context.read<PortfolioState>().sendTestAlert();
                      messenger.showSnackBar(const SnackBar(content: Text('Test alert sent.')));
                    } catch (e) {
                      messenger.showSnackBar(SnackBar(content: Text(e.toString())));
                    }
                  },
                  icon: const Icon(Icons.send_outlined),
                  label: const Text('Send a test alert'),
                ),
              ]),
            ),
    );
  }
}
