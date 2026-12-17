import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../theme/tokens.dart';

/// Opens a Paystack checkout in the browser, then lets the user confirm they
/// paid; [verify] asks the server, which also learns of payments by webhook.
/// Returns true once the server confirms the payment.
Future<bool> payWithPaystack(
  BuildContext context, {
  required String url,
  required String description,
  required Future<void> Function() verify,
  bool sandbox = false,
}) async {
  final uri = Uri.tryParse(url);
  if (uri == null) return false;
  await launchUrl(uri, mode: LaunchMode.externalApplication);
  if (!context.mounted) return false;
  final ok = await showDialog<bool>(
    context: context,
    barrierDismissible: false,
    builder: (_) => _ConfirmPaid(description: description, verify: verify, sandbox: sandbox),
  );
  return ok == true;
}

class _ConfirmPaid extends StatefulWidget {
  const _ConfirmPaid({required this.description, required this.verify, required this.sandbox});

  final String description;
  final Future<void> Function() verify;
  final bool sandbox;

  @override
  State<_ConfirmPaid> createState() => _ConfirmPaidState();
}

class _ConfirmPaidState extends State<_ConfirmPaid> {
  bool busy = false;
  String? error;

  Future<void> _check() async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await widget.verify();
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Finish paying'),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Complete the payment for ${widget.description} on the Paystack page, then '
              'come back and tap "I\'ve paid".'),
          if (widget.sandbox) ...[
            const SizedBox(height: 8),
            const Text('Test mode: use a Paystack test card. No real money moves.',
                style: TextStyle(color: TradeosColors.warning, fontSize: 12)),
          ],
          if (error != null) ...[
            const SizedBox(height: 8),
            Text(error!, style: const TextStyle(color: TradeosColors.loss, fontSize: 12)),
          ],
        ],
      ),
      actions: [
        TextButton(
          onPressed: busy ? null : () => Navigator.of(context).pop(false),
          child: const Text('Later'),
        ),
        FilledButton(
          onPressed: busy ? null : _check,
          child: Text(busy ? 'Checking…' : 'I\'ve paid'),
        ),
      ],
    );
  }
}
