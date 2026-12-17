import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../screens/creator_payout_screen.dart';
import '../services/api_client.dart';
import '../services/portfolio_state.dart';
import '../theme/tokens.dart';

/// "Share on marketplace" form for one of the user's bots.
Future<void> showPublishListingSheet(BuildContext context, Map<String, dynamic> bot) {
  return showModalBottomSheet(
    context: context,
    isScrollControlled: true,
    backgroundColor: TradeosColors.surface,
    builder: (_) => Padding(
      padding: EdgeInsets.only(bottom: MediaQuery.of(context).viewInsets.bottom),
      child: _PublishForm(bot: bot),
    ),
  );
}

class _PublishForm extends StatefulWidget {
  const _PublishForm({required this.bot});

  final Map<String, dynamic> bot;

  @override
  State<_PublishForm> createState() => _PublishFormState();
}

class _PublishFormState extends State<_PublishForm> {
  late final title = TextEditingController(text: '${widget.bot['name']}');
  final description = TextEditingController();
  double commission = 15;
  String priceType = 'profit_share';
  final price = TextEditingController(text: '99');
  bool needsPayout = false;
  bool reveal = false;
  bool busy = false;
  String? message;

  Future<void> _publish() async {
    setState(() {
        busy = true;
        message = null;
      });
    try {
      await context.read<PortfolioState>().publishBot({
        'bot_id': '${widget.bot['id']}',
        'title': title.text.trim(),
        'description': description.text.trim(),
        'commission_pct': commission.toStringAsFixed(0),
        'price_type': priceType,
        if (priceType == 'one_off' || priceType == 'monthly') 'price_zar': price.text.trim(),
        'reveal_params': reveal,
      });
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      if (mounted) {
        setState(() {
          message = e is ApiException ? e.message : e.toString();
          needsPayout = e is ApiException &&
              e.body is Map &&
              (e.body as Map)['code'] == 'payout_account_required';
        });
      }
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('Share on marketplace', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 18)),
          const SizedBox(height: 4),
          const Text(
            'Others can copy this bot\'s setup. Your keys and money are never shared; buyers see '
            'its real track record, not numbers you type.',
            style: TextStyle(fontSize: 12, color: TradeosColors.textMuted),
          ),
          TextField(controller: title, maxLength: 80, decoration: const InputDecoration(labelText: 'Title')),
          TextField(
            controller: description,
            maxLines: 3,
            maxLength: 2000,
            decoration: const InputDecoration(labelText: 'What it does, when it works best'),
          ),
          const Text('How copiers pay', style: TextStyle(fontWeight: FontWeight.w600)),
          const SizedBox(height: 6),
          Wrap(spacing: 6, children: [
            for (final o in const {
              'profit_share': 'Share of profits',
              'one_off': 'One-off price',
              'monthly': 'Monthly rent',
              'free': 'Free',
            }.entries)
              ChoiceChip(
                label: Text(o.value),
                selected: priceType == o.key,
                onSelected: (_) => setState(() => priceType = o.key),
              ),
          ]),
          const SizedBox(height: 8),
          if (priceType == 'profit_share') ...[
            Text('Your fee: ${commission.toStringAsFixed(0)}% of copiers\' profits',
                style: const TextStyle(fontWeight: FontWeight.w600)),
            Slider(
              value: commission,
              min: 0,
              max: 50,
              divisions: 50,
              label: '${commission.toStringAsFixed(0)}%',
              onChanged: (v) => setState(() => commission = v),
            ),
            const Text(
              'Charged only on live profits above each copy\'s previous best. Changing it later '
              'only affects new copies.',
              style: TextStyle(fontSize: 11, color: TradeosColors.textMuted),
            ),
          ],
          if (priceType == 'one_off' || priceType == 'monthly') ...[
            TextField(
              controller: price,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: InputDecoration(
                labelText: priceType == 'monthly' ? 'Rent per 30 days' : 'Price',
                prefixText: 'R ',
                helperText: 'R10 to R10,000. Paid by card through Paystack, straight to your '
                    'bank minus TRADΞOS\'s share.',
              ),
            ),
          ],
          if (priceType == 'free')
            const Text('Anyone can copy it at no cost.',
                style: TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Show my strategy settings', style: TextStyle(fontSize: 14)),
            subtitle: const Text('Off: copiers run it without seeing or changing the indicator settings.',
                style: TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
            value: reveal,
            onChanged: (v) => setState(() => reveal = v),
          ),
          if (message != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Text(message!, style: const TextStyle(color: TradeosColors.warning, fontSize: 12)),
            ),
          if (needsPayout)
            TextButton.icon(
              onPressed: () => Navigator.of(context).push(
                  MaterialPageRoute(builder: (_) => const CreatorPayoutScreen())),
              icon: const Icon(Icons.account_balance, size: 18),
              label: const Text('Add payout account'),
            ),
          SizedBox(
            width: double.infinity,
            child: ElevatedButton(onPressed: busy ? null : _publish, child: const Text('Publish')),
          ),
        ]),
      ),
    );
  }
}
