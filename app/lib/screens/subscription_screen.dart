import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../services/api_client.dart';
import '../services/auth_state.dart';
import '../theme/tokens.dart';
import '../widgets/error_banner.dart';

class SubscriptionScreen extends StatefulWidget {
  const SubscriptionScreen({super.key});

  @override
  State<SubscriptionScreen> createState() => _SubscriptionScreenState();
}

class _SubscriptionScreenState extends State<SubscriptionScreen> {
  Map<String, dynamic>? sub;
  List<Map<String, dynamic>> tiers = [];
  bool loading = true;
  String? message;
  Object? error;
  bool annual = false;
  bool busy = false;
  String? lastReference;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final api = context.read<AuthState>().api;
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final s = await api.get('/api/v1/billing/subscription/');
      final t = await api.get('/api/v1/billing/tiers/');
      if (!mounted) return;
      setState(() {
        sub = Map<String, dynamic>.from(s as Map);
        tiers = (t as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();
        loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        error = e;
        loading = false;
      });
    }
  }

  Future<void> _checkout(String tier) async {
    final api = context.read<AuthState>().api;
    final billingOn = sub?['billing_enabled'] == true;
    setState(() {
      busy = true;
      error = null;
      message = null;
    });
    try {
      final body = <String, dynamic>{
        'tier': tier,
        'provider': 'paystack',
        'interval': annual ? 'annual' : 'monthly',
      };
      if (!billingOn) {
        // Prefer mock sandbox checkout in DEBUG; fall back to dry-run activate
        body['mock'] = true;
      }
      final data = await api.post('/api/v1/billing/subscription/checkout/', body: body);
      final status = data['status']?.toString();
      final url = data['authorization_url'] ?? data['checkout_url'];
      final ref = data['reference']?.toString();
      lastReference = ref;

      if (status == 'activated_dry_run') {
        setState(() => message = data['disclaimer']?.toString() ?? 'Plan activated (dry-run).');
        await _load();
        return;
      }

      if (url != null) {
        final uri = Uri.tryParse(url.toString());
        if (uri != null && await canLaunchUrl(uri)) {
          await launchUrl(uri, mode: LaunchMode.externalApplication);
          setState(() {
            message =
                'Opened Paystack checkout. After payment, tap “Verify payment” '
                '(sandbox mock: verify immediately). Ref: $ref';
          });
        } else {
          await Clipboard.setData(ClipboardData(text: url.toString()));
          setState(() {
            message = 'Checkout URL copied to clipboard:\n$url\nRef: $ref';
          });
        }
      } else {
        setState(() {
          message = data['detail']?.toString() ?? data.toString();
        });
      }
      await _load();
    } catch (e) {
      // If mock not accepted, try dry-run activate
      if (e is ApiException && e.statusCode == 503) {
        try {
          final data = await api.post(
            '/api/v1/billing/subscription/checkout/',
            body: {
              'tier': tier,
              'provider': 'paystack',
              'dry_run_activate': true,
            },
          );
          setState(() {
            message = data['disclaimer']?.toString() ?? 'Activated dry-run.';
            error = null;
          });
          await _load();
          return;
        } catch (e2) {
          setState(() => error = e2);
          return;
        }
      }
      setState(() => error = e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> _verify() async {
    final ref = lastReference;
    if (ref == null || ref.isEmpty) {
      setState(() => message = 'No checkout reference yet — start checkout first.');
      return;
    }
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final data = await context.read<AuthState>().api.post(
        '/api/v1/billing/subscription/paystack/verify/',
        body: {'reference': ref, 'mock': true},
      );
      setState(() {
        message =
            'Verified. Tier=${data['tier']} (mock=${data['mock']}). ${data['disclaimer'] ?? ''}';
      });
      await _load();
    } catch (e) {
      setState(() => error = e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> _cancel() async {
    setState(() => busy = true);
    try {
      await context.read<AuthState>().api.post('/api/v1/billing/subscription/cancel/');
      await _load();
    } catch (e) {
      setState(() => error = e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Widget _renewalCard() {
    final end = DateTime.tryParse('${sub?['current_period_end'] ?? ''}')?.toLocal();
    String two(int n) => n.toString().padLeft(2, '0');
    final date = end == null ? null : '${end.year}-${two(end.month)}-${two(end.day)}';
    final card = sub?['card'] is Map ? Map<String, dynamic>.from(sub!['card'] as Map) : null;
    final pastDue = sub?['status'] == 'past_due';
    final String line;
    if (date == null) {
      line = 'No end date (set up manually).';
    } else if (sub?['auto_renew'] == true && card != null) {
      line = 'Renews on $date on ${card['brand'] ?? 'card'} ••${card['last4']}.';
    } else if (sub?['cancel_at_period_end'] == true) {
      line = 'Ends on $date. It won\'t renew.';
    } else {
      line = 'Paid until $date. Pay again before then to continue.';
    }
    return Card(
      color: pastDue ? TradeosColors.loss.withOpacity(0.12) : null,
      child: ListTile(
        leading: Icon(pastDue ? Icons.error_outline : Icons.event_repeat,
            color: pastDue ? TradeosColors.loss : null),
        title: Text(line),
        subtitle: pastDue
            ? Text('Renewal failed: ${sub?['last_renewal_error'] ?? ''}. Pay again within 3 '
                'days of the end date to keep your plan.',
                style: const TextStyle(color: TradeosColors.loss, fontSize: 12))
            : Text('${sub?['billing_interval'] == 'annual' ? 'Annual' : 'Monthly'} billing',
                style: const TextStyle(color: TradeosColors.textMuted, fontSize: 12)),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (loading) {
      return const Scaffold(body: Center(child: CircularProgressIndicator()));
    }
    final current = sub?['tier']?.toString() ?? 'shadow';
    final billingOn = sub?['billing_enabled'] == true;
    final livePlatform = sub?['live_trading_platform_enabled'] == true;

    return Scaffold(
      appBar: AppBar(title: const Text('Subscription')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (error != null) ErrorBanner(error, onRetry: _load),
          Card(
            child: ListTile(
              title: Text('Current plan: ${current.toUpperCase()}'),
              subtitle: Text(
                'Status ${sub?['status']} · '
                'Live platform ${livePlatform ? 'on' : 'off'} · '
                'Billing ${billingOn ? 'on' : 'sandbox/dry-run'}',
                style: const TextStyle(color: TradeosColors.textMuted, fontSize: 12),
              ),
            ),
          ),
          if (current != 'shadow') _renewalCard(),
          if (sub?['payments_mode'] == 'off')
            const Padding(
              padding: EdgeInsets.only(top: 8),
              child: Text('Payments aren\'t switched on yet on this server.',
                  style: TextStyle(color: TradeosColors.textMuted, fontSize: 12)),
            ),
          const SizedBox(height: 8),
          Text(
            sub?['disclaimer']?.toString() ??
                'Subscription only. No performance fees. No guaranteed returns.',
            style: const TextStyle(color: TradeosColors.warning, fontSize: 12),
          ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Annual billing (2 months free)', style: TextStyle(fontSize: 14)),
            value: annual,
            onChanged: busy ? null : (v) => setState(() => annual = v),
          ),
          ...tiers.map((t) {
            final key = t['key'].toString();
            final selected = key == current;
            final price = t['price_zar_monthly'] as int? ?? 0;
            final display = annual && price > 0 ? 'R${price * 10}/yr' : 'R$price/mo';
            return Card(
              color: selected ? TradeosColors.surfaceAlt : null,
              child: ListTile(
                title: Text('${t['display_name']} · $display'),
                subtitle: Text(
                  'Shadow: ${t['shadow_bots'] ?? '∞'} · Live: ${t['live_bots'] ?? '∞'} · Fees: none',
                  style: const TextStyle(fontSize: 12, color: TradeosColors.textMuted),
                ),
                trailing: selected
                    ? const Icon(Icons.check, color: TradeosColors.profit)
                    : (key == 'shadow'
                        ? null
                        : TextButton(
                            onPressed: busy ? null : () => _checkout(key),
                            child: Text(billingOn ? 'Pay' : 'Sandbox checkout'),
                          )),
              ),
            );
          }),
          const SizedBox(height: 12),
          OutlinedButton(
            onPressed: busy ? null : _verify,
            child: const Text('Verify payment (after Paystack)'),
          ),
          if (current != 'shadow') ...[
            const SizedBox(height: 8),
            OutlinedButton(
              onPressed: busy ? null : _cancel,
              child: Text(sub?['cancel_at_period_end'] == true
                  ? 'Cancelled: ends at the period end'
                  : 'Cancel plan (keeps it until the period ends)'),
            ),
          ],
          if (message != null) ...[
            const SizedBox(height: 12),
            SelectableText(
              message!,
              style: const TextStyle(fontSize: 12, color: TradeosColors.textMuted),
            ),
          ],
        ],
      ),
    );
  }
}
