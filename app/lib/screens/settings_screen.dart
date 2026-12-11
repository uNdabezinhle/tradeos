import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import '../services/auth_state.dart';
import '../theme/tokens.dart';
import 'account_screen.dart';
import 'alerts_screen.dart';
import 'risk_guard_screen.dart';
import 'seats_screen.dart';
import 'subscription_screen.dart';
import 'tax_report_screen.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key});

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  String? totpUri;
  final _totpCode = TextEditingController();
  final _label = TextEditingController(text: 'main');
  final _apiKey = TextEditingController();
  final _apiSecret = TextEditingController();
  final _region = TextEditingController(text: 'new-york');
  final _suffix = TextEditingController();
  String venueKey = 'binance';
  bool allowTrading = false;
  bool busy = false;
  String? message;
  List<Map<String, dynamic>> credentials = [];

  @override
  void initState() {
    super.initState();
    _loadCredentials();
  }

  @override
  void dispose() {
    _totpCode.dispose();
    _label.dispose();
    _apiKey.dispose();
    _apiSecret.dispose();
    _region.dispose();
    _suffix.dispose();
    super.dispose();
  }

  Future<void> _loadCredentials() async {
    try {
      final api = context.read<AuthState>().api;
      final raw = await api.get('/api/v1/auth/credentials/');
      final list = raw is List
          ? raw.map((e) => Map<String, dynamic>.from(e as Map)).toList()
          : <Map<String, dynamic>>[];
      if (mounted) setState(() => credentials = list);
    } catch (_) {}
  }

  Future<void> _enrolTotp() async {
    setState(() {
      busy = true;
      message = null;
    });
    try {
      final api = context.read<AuthState>().api;
      final data = await api.post('/api/v1/auth/totp/enrol/');
      setState(() => totpUri = data['provisioning_uri']?.toString());
    } catch (e) {
      setState(() => message = e.toString());
    } finally {
      setState(() => busy = false);
    }
  }

  Future<void> _confirmTotp() async {
    setState(() {
      busy = true;
      message = null;
    });
    try {
      final auth = context.read<AuthState>();
      final data = await auth.api.post(
        '/api/v1/auth/totp/confirm/',
        body: {'code': _totpCode.text.trim()},
      );
      final map = Map<String, dynamic>.from(data as Map);
      final codes = map.remove('recovery_codes');
      auth.setUser(map);
      setState(() {
        message = codes is List
            ? 'TOTP enabled. Recovery codes (save once): ${codes.join(', ')}'
            : 'Two-factor authentication enabled.';
        totpUri = null;
      });
    } catch (e) {
      setState(() => message = e.toString());
    } finally {
      setState(() => busy = false);
    }
  }

  Future<void> _saveCredential() async {
    setState(() {
      busy = true;
      message = null;
    });
    try {
      final api = context.read<AuthState>().api;
      await api.post(
        '/api/v1/auth/credentials/',
        body: {
          'venue': venueKey,
          'label': _label.text.trim(),
          'api_key': _apiKey.text.trim(),
          'api_secret': _apiSecret.text.trim(),
          'is_read_only': !allowTrading,
          if (venueKey == 'metatrader')
            'extra': {
              'region': _region.text.trim().isEmpty ? 'new-york' : _region.text.trim(),
              'symbol_suffix': _suffix.text.trim(),
            },
        },
      );
      _apiKey.clear();
      _apiSecret.clear();
      setState(() => message = 'Credential stored (encrypted). Only last-4 hint is shown.');
      await _loadCredentials();
    } catch (e) {
      setState(() => message = e.toString());
    } finally {
      setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final auth = context.watch<AuthState>();
    final user = auth.user ?? {};
    final totpOn = user['totp_enabled'] == true;

    return Scaffold(
      appBar: AppBar(title: const Text('Settings')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Card(
            child: ListTile(
              title: Text(user['email']?.toString() ?? ''),
              subtitle: Text(
                'Country ${user['country'] ?? '—'}'
                '${auth.isKeycloakSession ? ' · TRADΞOS ID' : ' · TOTP ${totpOn ? 'on' : 'off'}'}',
                style: const TextStyle(color: TradeosColors.textMuted),
              ),
            ),
          ),
          const SizedBox(height: 16),
          Card(
            child: ListTile(
              leading: const Icon(Icons.notifications_outlined),
              title: const Text('Alerts'),
              subtitle: const Text(
                'Email and Telegram for fills, stop-losses, errors, payouts',
                style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
              ),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => Navigator.of(context).push(
                MaterialPageRoute(builder: (_) => const AlertSettingsScreen()),
              ),
            ),
          ),
          const SizedBox(height: 8),
          Card(
            child: ListTile(
              leading: const Icon(Icons.receipt_long_outlined),
              title: const Text('Tax report (SARS)'),
              subtitle: const Text(
                'Tax-year gains for your return, with a CSV export',
                style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
              ),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => Navigator.of(context).push(
                MaterialPageRoute(builder: (_) => const TaxReportScreen()),
              ),
            ),
          ),
          const SizedBox(height: 8),
          Card(
            child: ListTile(
              leading: const Icon(Icons.shield_outlined),
              title: const Text('Risk guard'),
              subtitle: const Text(
                'Daily loss limit, total exposure, max bots, kill switch',
                style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
              ),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => Navigator.of(context).push(
                MaterialPageRoute(builder: (_) => const RiskGuardScreen()),
              ),
            ),
          ),
          const SizedBox(height: 16),
          if (auth.isKeycloakSession) ...[
            Card(
              child: ListTile(
                leading: const Icon(Icons.manage_accounts_outlined),
                title: const Text('Account & security'),
                subtitle: const Text(
                  'Profile, password, two-factor and signed-in devices',
                  style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
                ),
                trailing: const Icon(Icons.chevron_right),
                onTap: () => Navigator.of(context).push(
                  MaterialPageRoute(builder: (_) => const AccountScreen()),
                ),
              ),
            ),
          ] else ...[
          const Text('Two-factor authentication', style: TextStyle(fontWeight: FontWeight.w700)),
          const SizedBox(height: 8),
          const Text(
            'Required before live trading can be enabled (Phase 2).',
            style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
          ),
          const SizedBox(height: 8),
          if (!totpOn) ...[
            ElevatedButton(
              onPressed: busy ? null : _enrolTotp,
              child: const Text('Enrol authenticator'),
            ),
            if (totpUri != null) ...[
              const SizedBox(height: 12),
              SelectableText(
                totpUri!,
                style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted),
              ),
              TextButton.icon(
                onPressed: () {
                  Clipboard.setData(ClipboardData(text: totpUri!));
                  ScaffoldMessenger.of(context).showSnackBar(
                    const SnackBar(content: Text('Provisioning URI copied')),
                  );
                },
                icon: const Icon(Icons.copy, size: 16),
                label: const Text('Copy otpauth URI'),
              ),
              TextField(
                controller: _totpCode,
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(labelText: 'Confirm 6-digit code'),
              ),
              const SizedBox(height: 8),
              ElevatedButton(
                onPressed: busy ? null : _confirmTotp,
                child: const Text('Confirm TOTP'),
              ),
            ],
          ] else
            const Text(
              'TOTP is enabled. Store recovery codes offline if you saved them at enrolment.',
              style: TextStyle(color: TradeosColors.profit, fontSize: 12),
            ),
          ],
          const SizedBox(height: 24),
          const Text('Venue API keys', style: TextStyle(fontWeight: FontWeight.w700)),
          const SizedBox(height: 8),
          const Text(
            'Keys are Fernet-encrypted at rest. Responses only show the last 4 characters. '
            'Prefer read-only keys until live trading ships.',
            style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
          ),
          const SizedBox(height: 8),
          ...credentials.map(
            (c) => Card(
              child: ListTile(
                title: Text('${c['venue']} · ${c['label']}'),
                subtitle: Text(
                  'Hint ****${c['key_hint']} · ${c['is_read_only'] == true ? 'read-only' : 'trading'}',
                  style: const TextStyle(color: TradeosColors.textMuted, fontSize: 12),
                ),
              ),
            ),
          ),
          const SizedBox(height: 8),
          DropdownButtonFormField<String>(
            value: venueKey,
            decoration: const InputDecoration(labelText: 'Venue'),
            items: const [
              DropdownMenuItem(value: 'binance', child: Text('Binance')),
              DropdownMenuItem(value: 'metatrader', child: Text('MetaTrader 4/5 (via MetaApi)')),
              DropdownMenuItem(value: 'luno', child: Text('Luno')),
              DropdownMenuItem(value: 'alpaca', child: Text('Alpaca')),
              DropdownMenuItem(value: 'ibkr', child: Text('Interactive Brokers')),
            ],
            onChanged: (v) => setState(() => venueKey = v ?? 'binance'),
          ),
          if (venueKey == 'metatrader')
            const Padding(
              padding: EdgeInsets.only(top: 8),
              child: Text(
                '1. Create a MetaApi account at metaapi.cloud and add your broker\'s MT4 or MT5 '
                'login there (a demo account is fine).\n'
                '2. Paste the MetaApi token and that account\'s ID below. Your broker '
                'password stays with MetaApi; TRADΞOS stores only the token, encrypted.',
                style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
              ),
            ),
          const SizedBox(height: 8),
          TextField(controller: _label, decoration: const InputDecoration(labelText: 'Label')),
          const SizedBox(height: 8),
          TextField(
            controller: _apiKey,
            decoration: InputDecoration(
                labelText: venueKey == 'metatrader' ? 'MetaApi token' : 'API key'),
          ),
          const SizedBox(height: 8),
          TextField(
            controller: _apiSecret,
            obscureText: venueKey != 'metatrader',
            decoration: InputDecoration(
                labelText: venueKey == 'metatrader' ? 'MetaApi account ID' : 'API secret'),
          ),
          if (venueKey == 'metatrader') ...[
            const SizedBox(height: 8),
            TextField(
              controller: _region,
              decoration: const InputDecoration(
                labelText: 'MetaApi region',
                helperText: 'Shown on your MetaApi account page, e.g. new-york or london',
              ),
            ),
            const SizedBox(height: 8),
            TextField(
              controller: _suffix,
              decoration: const InputDecoration(
                labelText: 'Broker symbol suffix (optional)',
                helperText: 'If your broker names EURUSD as EURUSD.m, enter .m',
              ),
            ),
          ],
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Allow trading with this key', style: TextStyle(fontSize: 14)),
            subtitle: const Text(
              'Off = read-only: prices and demo bots only. Needed on for a bot to go live.',
              style: TextStyle(fontSize: 11, color: TradeosColors.textMuted),
            ),
            value: allowTrading,
            onChanged: (v) => setState(() => allowTrading = v),
          ),
          const SizedBox(height: 12),
          ElevatedButton(
            onPressed: busy ? null : _saveCredential,
            child: const Text('Store encrypted credential'),
          ),
          if (message != null) ...[
            const SizedBox(height: 12),
            Text(message!, style: const TextStyle(color: TradeosColors.warning, fontSize: 12)),
          ],
          const SizedBox(height: 24),
          const Text('Live trading', style: TextStyle(fontWeight: FontWeight.w700)),
          const SizedBox(height: 8),
          const Text(
            'Requires TOTP, platform legal gate, and explicit risk acknowledgement. '
            'Phase 2 — disabled until LIVE_TRADING_ENABLED and LEGAL_LIVE_APPROVED.',
            style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
          ),
          const SizedBox(height: 8),
          ElevatedButton(
            onPressed: busy
                ? null
                : () async {
                    setState(() {
                      busy = true;
                      message = null;
                    });
                    try {
                      final data = await auth.api.post(
                        '/api/v1/auth/live/enable/',
                        body: {'acknowledge_live_risk': true},
                      );
                      if (data is Map) {
                        auth.setUser(Map<String, dynamic>.from(data));
                        setState(() => message = 'Live trading enabled on your account.');
                      }
                    } catch (e) {
                      setState(() => message = e.toString());
                    } finally {
                      setState(() => busy = false);
                    }
                  },
            child: const Text('Enable live trading (acknowledge risk)'),
          ),
          const SizedBox(height: 8),
          OutlinedButton(
            onPressed: () {
              Navigator.of(context).push(
                MaterialPageRoute(builder: (_) => const SubscriptionScreen()),
              );
            },
            child: const Text('Subscription & tiers'),
          ),
          const SizedBox(height: 8),
          OutlinedButton(
            onPressed: () {
              Navigator.of(context).push(
                MaterialPageRoute(builder: (_) => const SeatsScreen()),
              );
            },
            child: const Text('Desk seats'),
          ),
          const SizedBox(height: 8),
          OutlinedButton(
            style: OutlinedButton.styleFrom(foregroundColor: TradeosColors.loss),
            onPressed: () async {
              final ok = await showDialog<bool>(
                context: context,
                builder: (ctx) => AlertDialog(
                  title: const Text('Kill switch?'),
                  content: const Text(
                    'Immediately stop all of your running bots. '
                    'This cannot undo open venue orders already sent.',
                  ),
                  actions: [
                    TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
                    ElevatedButton(
                      style: ElevatedButton.styleFrom(backgroundColor: TradeosColors.loss),
                      onPressed: () => Navigator.pop(ctx, true),
                      child: const Text('Stop all bots'),
                    ),
                  ],
                ),
              );
              if (ok == true) {
                try {
                  final data = await auth.api.post('/api/v1/ops/kill-switch/', body: {});
                  setState(() => message = 'Stopped ${data['stopped']} bot(s). ${data['detail'] ?? ''}');
                } catch (e) {
                  setState(() => message = e.toString());
                }
              }
            },
            child: const Text('Kill switch — stop my bots'),
          ),
          const SizedBox(height: 16),
          OutlinedButton(
            onPressed: () async {
              try {
                final data = await auth.api.get('/api/v1/auth/me/export/');
                setState(() => message = 'Data export ready (${(data as Map).keys.join(', ')}).');
              } catch (e) {
                setState(() => message = e.toString());
              }
            },
            child: const Text('Export my data (POPIA)'),
          ),
          const SizedBox(height: 8),
          OutlinedButton(
            style: OutlinedButton.styleFrom(foregroundColor: TradeosColors.loss),
            onPressed: () async {
              final ok = await showDialog<bool>(
                context: context,
                builder: (ctx) => AlertDialog(
                  title: const Text('Delete account?'),
                  content: const Text(
                    'This deactivates your account and removes personal identifiers. '
                    'This cannot be undone.',
                  ),
                  actions: [
                    TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
                    ElevatedButton(
                      style: ElevatedButton.styleFrom(backgroundColor: TradeosColors.loss),
                      onPressed: () => Navigator.pop(ctx, true),
                      child: const Text('Delete'),
                    ),
                  ],
                ),
              );
              if (ok == true) {
                try {
                  await auth.api.post('/api/v1/auth/me/delete/', body: {'confirm': true});
                  await auth.logout();
                } catch (e) {
                  setState(() => message = e.toString());
                }
              }
            },
            child: const Text('Delete account (POPIA)'),
          ),
          const SizedBox(height: 24),
          OutlinedButton(
            onPressed: () => auth.logout(),
            child: const Text('Sign out'),
          ),
        ],
      ),
    );
  }
}
