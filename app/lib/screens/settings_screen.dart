import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/auth_state.dart';
import '../theme/tokens.dart';
import 'account_screen.dart';
import 'alerts_screen.dart';
import 'risk_guard_screen.dart';
import 'seats_screen.dart';
import 'settings/api_keys_screen.dart';
import 'settings/credits_screen.dart';
import 'settings/live_trading_screen.dart';
import 'settings/security_screen.dart';
import 'settings/trading_preferences_screen.dart';
import 'subscription_screen.dart';
import 'tax_report_screen.dart';

/// Settings hub: one short page of sections; each row opens its own screen.
/// Destructive actions live in the Danger zone at the bottom.
class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key});

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  void _open(Widget screen) {
    Navigator.of(context).push(MaterialPageRoute(builder: (_) => screen));
  }

  void _toast(String text) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  }

  Future<bool> _confirm({
    required String title,
    required String body,
    required String action,
  }) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(title),
        content: Text(body),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(
            style: ElevatedButton.styleFrom(backgroundColor: TradeosColors.loss),
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(action),
          ),
        ],
      ),
    );
    return ok == true;
  }

  Future<void> _killSwitch(AuthState auth) async {
    final ok = await _confirm(
      title: 'Stop all my bots?',
      body: 'Every running bot stops now. Orders already sent to an exchange are not '
          'cancelled.',
      action: 'Stop all bots',
    );
    if (!ok) return;
    try {
      final data = await auth.api.post('/api/v1/ops/kill-switch/', body: {});
      _toast('Stopped ${data['stopped']} bot(s).');
    } catch (e) {
      _toast(e.toString());
    }
  }

  Future<void> _export(AuthState auth) async {
    try {
      final data = await auth.api.get('/api/v1/auth/me/export/');
      _toast('Data export ready (${(data as Map).keys.join(', ')}).');
    } catch (e) {
      _toast(e.toString());
    }
  }

  Future<void> _deleteAccount(AuthState auth) async {
    final ok = await _confirm(
      title: 'Delete your account?',
      body: 'Your bots stop, your API keys are deleted and your personal details are '
          'removed. This cannot be undone.',
      action: 'Delete account',
    );
    if (!ok) return;
    try {
      await auth.api.post('/api/v1/auth/me/delete/', body: {'confirm': true});
      await auth.logout();
    } catch (e) {
      _toast(e.toString());
    }
  }

  @override
  Widget build(BuildContext context) {
    final auth = context.watch<AuthState>();
    final user = auth.user ?? {};
    final totpOn = user['totp_enabled'] == true;
    final name = '${user['full_name'] ?? ''}'.trim();

    return Scaffold(
      appBar: AppBar(title: const Text('Settings')),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
        children: [
          Card(
            child: ListTile(
              leading: CircleAvatar(
                backgroundColor: TradeosColors.surfaceAlt,
                child: Text(
                  (name.isNotEmpty ? name : '${user['email'] ?? '?'}')[0].toUpperCase(),
                  style: const TextStyle(color: TradeosColors.text),
                ),
              ),
              title: Text(name.isNotEmpty ? name : '${user['email'] ?? ''}'),
              subtitle: Text(
                [
                  if (name.isNotEmpty) '${user['email']}',
                  auth.isKeycloakSession ? 'TRADΞOS ID' : (totpOn ? '2FA on' : '2FA off'),
                ].join(' · '),
                style: const TextStyle(color: TradeosColors.textMuted, fontSize: 12),
              ),
            ),
          ),
          const _Section('Account'),
          _Group([
            _Row(
              icon: Icons.shield_outlined,
              title: 'Account & security',
              subtitle: totpOn
                  ? 'Password, two-factor, signed-in devices'
                  : 'Two-factor is off. Turn it on here.',
              warn: !totpOn && !auth.isKeycloakSession,
              onTap: () => _open(
                auth.isKeycloakSession ? const AccountScreen() : const SecurityScreen(),
              ),
            ),
          ]),
          const _Section('Trading'),
          _Group([
            _Row(
              icon: Icons.tune,
              title: 'Trading preferences',
              subtitle: 'Display currency and defaults for new bots',
              onTap: () => _open(const TradingPreferencesScreen()),
            ),
            _Row(
              icon: Icons.key_outlined,
              title: 'Exchange API keys',
              subtitle: 'Add, test, replace or delete keys',
              onTap: () => _open(const ApiKeysScreen()),
            ),
            _Row(
              icon: Icons.health_and_safety_outlined,
              title: 'Risk guard',
              subtitle: 'Daily loss limit and stop-all switch',
              onTap: () => _open(const RiskGuardScreen()),
            ),
            _Row(
              icon: Icons.bolt_outlined,
              title: 'Live trading',
              subtitle: user['live_trading_enabled'] == true
                  ? 'Accepted on your account'
                  : 'See what\'s needed before bots can trade real money',
              onTap: () => _open(const LiveTradingScreen()),
            ),
          ]),
          const _Section('Notifications'),
          _Group([
            _Row(
              icon: Icons.notifications_outlined,
              title: 'Alerts',
              subtitle: 'Email, Telegram and push',
              onTap: () => _open(const AlertSettingsScreen()),
            ),
          ]),
          const _Section('Reports & data'),
          _Group([
            _Row(
              icon: Icons.receipt_long_outlined,
              title: 'Tax report (SARS)',
              subtitle: 'Gains and losses by tax year',
              onTap: () => _open(const TaxReportScreen()),
            ),
            _Row(
              icon: Icons.download_outlined,
              title: 'Export my data',
              subtitle: 'Everything TRADΞOS holds about you (POPIA)',
              onTap: () => _export(auth),
            ),
          ]),
          const _Section('Plan'),
          _Group([
            _Row(
              icon: Icons.workspace_premium_outlined,
              title: 'Subscription',
              subtitle: 'Your plan and limits',
              onTap: () => _open(const SubscriptionScreen()),
            ),
            _Row(
              icon: Icons.bolt,
              title: 'Credits & add-ons',
              subtitle: 'Backtest credits, extra bot slots, fast bots',
              onTap: () => _open(const CreditsScreen()),
            ),
            _Row(
              icon: Icons.groups_outlined,
              title: 'Desk seats',
              subtitle: 'Team members on your plan',
              onTap: () => _open(const SeatsScreen()),
            ),
          ]),
          const SizedBox(height: 16),
          OutlinedButton.icon(
            onPressed: () => auth.logout(),
            icon: const Icon(Icons.logout, size: 18),
            label: const Text('Sign out'),
          ),
          const _Section('Danger zone', color: TradeosColors.loss),
          Card(
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(12),
              side: BorderSide(color: TradeosColors.loss.withOpacity(0.5)),
            ),
            child: Column(
              children: [
                _Row(
                  icon: Icons.stop_circle_outlined,
                  title: 'Stop all my bots',
                  subtitle: 'Kill switch: stops every running bot now',
                  danger: true,
                  onTap: () => _killSwitch(auth),
                ),
                const Divider(height: 1),
                _Row(
                  icon: Icons.delete_forever_outlined,
                  title: 'Delete account',
                  subtitle: 'Permanent. Stops bots and removes your details',
                  danger: true,
                  onTap: () => _deleteAccount(auth),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _Section extends StatelessWidget {
  const _Section(this.title, {this.color = TradeosColors.textMuted});
  final String title;
  final Color color;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(4, 20, 4, 6),
        child: Text(
          title.toUpperCase(),
          style: TextStyle(
              color: color, fontSize: 11, fontWeight: FontWeight.w700, letterSpacing: 0.8),
        ),
      );
}

class _Group extends StatelessWidget {
  const _Group(this.rows);
  final List<Widget> rows;

  @override
  Widget build(BuildContext context) => Card(
        child: Column(
          children: [
            for (var i = 0; i < rows.length; i++) ...[
              if (i > 0) const Divider(height: 1, indent: 56),
              rows[i],
            ],
          ],
        ),
      );
}

class _Row extends StatelessWidget {
  const _Row({
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.onTap,
    this.warn = false,
    this.danger = false,
  });

  final IconData icon;
  final String title;
  final String subtitle;
  final VoidCallback onTap;
  final bool warn;
  final bool danger;

  @override
  Widget build(BuildContext context) {
    final tint = danger ? TradeosColors.loss : (warn ? TradeosColors.warning : null);
    return ListTile(
      leading: Icon(icon, color: tint),
      title: Text(title, style: TextStyle(color: danger ? TradeosColors.loss : null)),
      subtitle: Text(
        subtitle,
        style: TextStyle(color: warn ? TradeosColors.warning : TradeosColors.textMuted, fontSize: 12),
      ),
      trailing: danger ? null : const Icon(Icons.chevron_right),
      onTap: onTap,
    );
  }
}
