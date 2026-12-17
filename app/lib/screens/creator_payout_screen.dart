import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/auth_state.dart';
import '../theme/tokens.dart';

/// Creator payout bank account for paid marketplace listings. Paystack pays
/// creators straight from each sale; TRADΞOS keeps its share.
class CreatorPayoutScreen extends StatefulWidget {
  const CreatorPayoutScreen({super.key});

  @override
  State<CreatorPayoutScreen> createState() => _CreatorPayoutScreenState();
}

class _CreatorPayoutScreenState extends State<CreatorPayoutScreen> {
  final _name = TextEditingController();
  final _number = TextEditingController();
  List<Map<String, dynamic>> banks = [];
  String? bankCode;
  Map<String, dynamic>? account;
  String share = '20';
  bool loading = true;
  bool busy = false;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _name.dispose();
    _number.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    final api = context.read<AuthState>().api;
    try {
      final a = Map<String, dynamic>.from(
          await api.get('/api/v1/marketplace/payout-account/') as Map);
      List<Map<String, dynamic>> b = [];
      try {
        final raw = await api.get('/api/v1/wallet/banks/');
        b = ((raw as Map)['banks'] as List? ?? [])
            .map((e) => Map<String, dynamic>.from(e as Map))
            .toList();
      } catch (_) {}
      if (!mounted) return;
      setState(() {
        account = a['account'] is Map ? Map<String, dynamic>.from(a['account'] as Map) : null;
        share = '${a['platform_share_pct'] ?? '20'}';
        banks = b;
        loading = false;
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

  Future<void> _save() async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await context.read<AuthState>().api.post('/api/v1/marketplace/payout-account/', body: {
        'account_name': _name.text.trim(),
        'bank_code': bankCode ?? '',
        'account_number': _number.text.trim(),
      });
      await _load();
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(const SnackBar(content: Text('Payout account saved')));
      }
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    const muted = TextStyle(color: TradeosColors.textMuted, fontSize: 12);
    return Scaffold(
      appBar: AppBar(title: const Text('Creator payouts')),
      body: loading
          ? const Center(child: CircularProgressIndicator())
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                Text(
                  'To sell or rent a strategy, add the bank account Paystack should pay you '
                  'into. Each sale is split at checkout: you get the price minus TRADΞOS\'s '
                  '$share% and Paystack\'s fee, paid out by Paystack on its normal schedule. '
                  'TRADΞOS never holds your money.',
                  style: muted,
                ),
                const SizedBox(height: 12),
                if (account != null)
                  Card(
                    child: ListTile(
                      leading: const Icon(Icons.account_balance, color: TradeosColors.profit),
                      title: Text('${account!['account_name']}'),
                      subtitle: Text('${account!['bank_name']} ••${account!['account_last4']}',
                          style: muted),
                    ),
                  ),
                const SizedBox(height: 12),
                Text(account == null ? 'Add your bank account' : 'Replace it',
                    style: const TextStyle(fontWeight: FontWeight.w700)),
                const SizedBox(height: 8),
                TextField(
                    controller: _name,
                    decoration: const InputDecoration(labelText: 'Account holder name')),
                const SizedBox(height: 8),
                DropdownButtonFormField<String>(
                  value: bankCode,
                  isExpanded: true,
                  decoration: const InputDecoration(labelText: 'Bank'),
                  items: [
                    for (final b in banks)
                      DropdownMenuItem(value: '${b['code']}', child: Text('${b['name']}')),
                  ],
                  onChanged: (v) => setState(() => bankCode = v),
                ),
                const SizedBox(height: 8),
                TextField(
                  controller: _number,
                  keyboardType: TextInputType.number,
                  decoration: const InputDecoration(labelText: 'Account number'),
                ),
                if (error != null) ...[
                  const SizedBox(height: 8),
                  Text(error!, style: const TextStyle(color: TradeosColors.loss)),
                ],
                const SizedBox(height: 16),
                FilledButton(
                  onPressed: busy ? null : _save,
                  child: Text(busy ? 'Saving…' : 'Save payout account'),
                ),
              ],
            ),
    );
  }
}
