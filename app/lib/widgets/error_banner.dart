import 'package:flutter/material.dart';

import '../services/api_client.dart';
import '../theme/tokens.dart';

/// Friendly error surface for partner demos (avoid raw stack traces).
class ErrorBanner extends StatelessWidget {
  const ErrorBanner(this.error, {super.key, this.onRetry});

  final Object? error;
  final VoidCallback? onRetry;

  static String friendly(Object? error) {
    if (error == null) return '';
    if (error is ApiException) {
      final m = error.message;
      if (m.contains('Connection') || m.contains('Failed host') || m.contains('Socket')) {
        return 'Cannot reach the API. Start the demo stack (scripts/dev_demo.ps1) '
            'and check TRADEOS_API.';
      }
      if (error.statusCode == 401) {
        return 'Session expired — sign in again.';
      }
      if (error.statusCode == 403) {
        return m.isNotEmpty ? m : 'Not permitted for your account or tier.';
      }
      if (error.statusCode == 429) {
        return 'Too many requests — wait a moment and try again.';
      }
      if (error.statusCode >= 500) {
        return 'Server error. If this persists, check API logs and /api/v1/ops/health/.';
      }
      return m.isNotEmpty ? m : 'Request failed (${error.statusCode}).';
    }
    final s = error.toString();
    if (s.contains('SocketException') || s.contains('ClientException')) {
      return 'Cannot reach the API. Is the backend running on the configured host?';
    }
    return s.replaceFirst('Exception: ', '');
  }

  @override
  Widget build(BuildContext context) {
    if (error == null) return const SizedBox.shrink();
    final text = friendly(error);
    if (text.isEmpty) return const SizedBox.shrink();
    return Card(
      color: TradeosColors.loss.withOpacity(0.12),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Row(
          children: [
            const Icon(Icons.error_outline, color: TradeosColors.loss, size: 20),
            const SizedBox(width: 10),
            Expanded(
              child: Text(
                text,
                style: const TextStyle(fontSize: 13, height: 1.3),
              ),
            ),
            if (onRetry != null)
              TextButton(onPressed: onRetry, child: const Text('Retry')),
          ],
        ),
      ),
    );
  }
}
