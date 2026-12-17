import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import '../theme/format.dart';

/// Add funds (Paystack, ZAR → USDT) and withdraw to a bank account.
class FundingCard extends StatefulWidget {
  const FundingCard({super.key});

  @override
  State<FundingCard> createState() => _FundingCardState();
}

class _FundingCardState extends State<FundingCard> {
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
      final d = await context.read<PortfolioState>().fundingOverview();
      if (mounted) {
        setState(() {
          data = d;
          error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    }
  }

  List<Map<String, dynamic>> _list(String key) =>
      ((data?[key] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();

  Future<void> _run(Future<String?> Function() action) async {
    final messenger = ScaffoldMessenger.of(context);
    setState(() => busy = true);
    try {
      final msg = await action();
      if (msg != null) messenger.showSnackBar(SnackBar(content: Text(msg)));
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.toString())));
    } finally {
      if (mounted) setState(() => busy = false);
    }
    await _load();
  }

  Future<String?> _ask(String title, String label, {String? helper}) async {
    final ctrl = TextEditingController();
    final result = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(title),
        content: TextField(
          controller: ctrl,
          autofocus: true,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          decoration: InputDecoration(labelText: label, helperText: helper, helperMaxLines: 3),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, ctrl.text.trim()), child: const Text('Continue')),
        ],
      ),
    );
    return (result == null || result.isEmpty) ? null : result;
  }

  Future<void> _addFunds() async {
    final rates = Map<String, dynamic>.from((data?['rates_zar_per_usdt'] as Map?) ?? {});
    final limits = Map<String, dynamic>.from((data?['limits'] as Map?) ?? {});
    final amount = await _ask(
      'Add funds',
      'Amount in rand (ZAR)',
      helper: 'R${fmtAmount(limits['min_deposit_zar'])}–R${fmtAmount(limits['max_deposit_zar'])}. '
          'Credited as USDT at R${rates['deposit'] ?? '—'} per USDT.',
    );
    if (amount == null || !mounted) return;
    final portfolio = context.read<PortfolioState>();
    await _run(() async {
      final r = await portfolio.startDeposit(amount);
      final url = Uri.parse('${r['authorization_url']}');
      await launchUrl(url, mode: LaunchMode.externalApplication);
      final dep = Map<String, dynamic>.from(r['deposit'] as Map);
      return 'Complete the payment, then tap "Check payment". '
          'You will receive ${fmtAmount(dep['amount_usdt'])} USDT.';
    });
  }

  Future<void> _check(String reference) async {
    final portfolio = context.read<PortfolioState>();
    await _run(() async {
      final d = await portfolio.verifyDeposit(reference);
      return d['status'] == 'credited'
          ? 'Credited ${fmtAmount(d['amount_usdt'])} USDT.'
          : 'Payment not confirmed yet (${d['status']}).';
    });
  }

  Future<void> _addBank() async {
    final portfolio = context.read<PortfolioState>();
    List<Map<String, dynamic>> banks;
    try {
      banks = await portfolio.payoutBanks();
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString())));
      return;
    }
    if (!mounted) return;
    final name = TextEditingController();
    final number = TextEditingController();
    String? bankCode = banks.isNotEmpty ? '${banks.first['code']}' : null;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: const Text('Add bank account'),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            DropdownButtonFormField<String>(
              value: bankCode,
              isExpanded: true,
              decoration: const InputDecoration(labelText: 'Bank'),
              items: [
                for (final b in banks)
                  DropdownMenuItem(value: '${b['code']}', child: Text('${b['name']}')),
              ],
              onChanged: (v) => setLocal(() => bankCode = v),
            ),
            TextField(controller: name, decoration: const InputDecoration(labelText: 'Account holder')),
            TextField(
              controller: number,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(
                labelText: 'Account number',
                helperText: 'Sent to Paystack only; we keep the last 4 digits.',
              ),
            ),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save')),
          ],
        ),
      ),
    );
    if (ok != true || bankCode == null) return;
    await _run(() async {
      await portfolio.addPayoutMethod(
        accountName: name.text.trim(),
        accountNumber: number.text.trim(),
        bankCode: bankCode!,
      );
      return 'Bank account added.';
    });
  }

  Future<void> _withdraw() async {
    final methods = _list('payout_methods');
    if (methods.isEmpty) {
      await _addBank();
      return;
    }
    final rates = Map<String, dynamic>.from((data?['rates_zar_per_usdt'] as Map?) ?? {});
    final limits = Map<String, dynamic>.from((data?['limits'] as Map?) ?? {});
    final m = methods.first;
    final amount = await _ask(
      'Withdraw to ${m['bank_name']} ••${m['account_last4']}',
      'Amount in USDT',
      helper: 'Paid at R${rates['withdrawal'] ?? '—'} per USDT after review. '
          'Minimum ${fmtAmount(limits['min_withdrawal_usdt'])} USDT, '
          'up to ${fmtAmount(limits['max_withdrawal_usdt_per_day'])} USDT a day.',
    );
    if (amount == null || !mounted) return;
    final portfolio = context.read<PortfolioState>();
    await _run(() async {
      await portfolio.requestWithdrawal(amount, '${m['id']}');
      return 'Withdrawal requested. The amount is held until it is paid.';
    });
  }

  Future<void> _cancel(String id) async {
    final portfolio = context.read<PortfolioState>();
    await _run(() async {
      await portfolio.cancelWithdrawal(id);
      return 'Withdrawal cancelled; funds returned.';
    });
  }

  @override
  Widget build(BuildContext context) {
    if (error != null && data == null) {
      return Text(error!, style: const TextStyle(color: TradeosColors.loss, fontSize: 12));
    }
    if (data == null) return const SizedBox.shrink();
    final mode = '${data!['mode']}';
    final on = mode != 'off';
    final deposits = _list('deposits');
    final withdrawals = _list('withdrawals');
    final methods = _list('payout_methods');
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            const Text('Add & withdraw funds', style: TextStyle(fontWeight: FontWeight.w700)),
            const Spacer(),
            if (mode == 'sandbox')
              const Chip(label: Text('Sandbox'), visualDensity: VisualDensity.compact),
          ]),
          const SizedBox(height: 4),
          Text('${data!['note']}', style: const TextStyle(fontSize: 12, color: TradeosColors.textMuted)),
          const SizedBox(height: 12),
          Wrap(spacing: 8, runSpacing: 8, children: [
            FilledButton.icon(
              onPressed: on && !busy ? _addFunds : null,
              icon: const Icon(Icons.add),
              label: const Text('Add funds'),
            ),
            OutlinedButton.icon(
              onPressed: on && !busy ? _withdraw : null,
              icon: const Icon(Icons.account_balance),
              label: const Text('Withdraw'),
            ),
            if (on)
              TextButton(onPressed: busy ? null : _addBank, child: const Text('Add bank account')),
          ]),
          for (final m in methods)
            ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              leading: const Icon(Icons.account_balance_outlined, size: 18),
              title: Text('${m['bank_name']} ••${m['account_last4']}'),
              subtitle: Text('${m['account_name']}'),
              trailing: IconButton(
                icon: const Icon(Icons.delete_outline, size: 18),
                tooltip: 'Remove',
                onPressed: busy
                    ? null
                    : () => _run(() async {
                          await context.read<PortfolioState>().removePayoutMethod('${m['id']}');
                          return 'Bank account removed.';
                        }),
              ),
            ),
          if (deposits.isNotEmpty || withdrawals.isNotEmpty) const Divider(height: 24),
          for (final d in deposits)
            ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              title: Text('Top-up R${fmtAmount(d['amount_zar'])} → ${fmtAmount(d['amount_usdt'])} USDT',
                  style: tabular(const TextStyle(fontSize: 13))),
              subtitle: Text('${d['status']}${(d['failure'] ?? '').toString().isEmpty ? '' : ' · ${d['failure']}'}'),
              trailing: d['status'] == 'pending'
                  ? TextButton(
                      onPressed: busy ? null : () => _check('${d['reference']}'),
                      child: const Text('Check payment'),
                    )
                  : null,
            ),
          for (final w in withdrawals)
            ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              title: Text('Withdraw ${fmtAmount(w['amount_usdt'])} USDT → R${fmtAmount(w['amount_zar'])}',
                  style: tabular(const TextStyle(fontSize: 13))),
              subtitle: Text('${w['status']} · ••${w['account_last4']}'
                  '${(w['note'] ?? '').toString().isEmpty ? '' : ' · ${w['note']}'}'),
              trailing: w['status'] == 'requested'
                  ? TextButton(
                      onPressed: busy ? null : () => _cancel('${w['id']}'),
                      child: const Text('Cancel'),
                    )
                  : null,
            ),
        ]),
      ),
    );
  }
}
