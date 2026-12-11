import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';

/// TradingView alert URL for bots using the "TradingView alerts" strategy.
class WebhookCard extends StatefulWidget {
  const WebhookCard({super.key, required this.botId});

  final String botId;

  @override
  State<WebhookCard> createState() => _WebhookCardState();
}

class _WebhookCardState extends State<WebhookCard> {
  Map<String, dynamic>? info;
  String? freshUrl;
  String? error;
  bool busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final raw = await context.read<PortfolioState>().api.get('/api/v1/bots/${widget.botId}/webhook/');
      if (mounted) setState(() => info = Map<String, dynamic>.from(raw as Map));
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    }
  }

  Future<void> _issue() async {
    setState(() => busy = true);
    try {
      final raw = await context.read<PortfolioState>().api.post('/api/v1/bots/${widget.botId}/webhook/');
      final r = Map<String, dynamic>.from(raw as Map);
      if (!mounted) return;
      setState(() => freshUrl = '${r['url']}');
      await _load();
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> _disable() async {
    await context.read<PortfolioState>().api.delete('/api/v1/bots/${widget.botId}/webhook/');
    if (!mounted) return;
    setState(() => freshUrl = null);
    await _load();
  }

  void _copy(String text, String what) {
    Clipboard.setData(ClipboardData(text: text));
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$what copied')));
  }

  @override
  Widget build(BuildContext context) {
    final i = info;
    final enabled = i?['enabled'] == true;
    final signals = ((i?['signals'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            const Icon(Icons.webhook_outlined, size: 18),
            const SizedBox(width: 8),
            const Text('TradingView alerts', style: TextStyle(fontWeight: FontWeight.w700)),
            const Spacer(),
            if (enabled) Text('URL ••${i?['token_hint']}', style: const TextStyle(fontSize: 12)),
          ]),
          const SizedBox(height: 6),
          const Text(
            'Create an alert in TradingView, tick Webhook URL, paste the URL and use the message below. '
            'Actions: buy, sell, short, cover, exit. Optional size_pct (1–100).',
            style: TextStyle(fontSize: 12, color: TradeosColors.textMuted),
          ),
          if (error != null) Text(error!, style: const TextStyle(color: TradeosColors.loss, fontSize: 12)),
          if (freshUrl != null) ...[
            const SizedBox(height: 8),
            const Text('Copy it now: it won\'t be shown again.',
                style: TextStyle(fontSize: 12, color: TradeosColors.warning)),
            SelectableText(freshUrl!, style: const TextStyle(fontSize: 12)),
            TextButton.icon(
              onPressed: () => _copy(freshUrl!, 'URL'),
              icon: const Icon(Icons.copy, size: 16),
              label: const Text('Copy URL'),
            ),
          ],
          if (i?['message'] != null) ...[
            const SizedBox(height: 4),
            SelectableText('${i!['message']}', style: tabular(const TextStyle(fontSize: 11))),
            TextButton.icon(
              onPressed: () => _copy('${i['message']}', 'Message'),
              icon: const Icon(Icons.copy, size: 16),
              label: const Text('Copy message'),
            ),
          ],
          Wrap(spacing: 8, children: [
            FilledButton.tonal(
              onPressed: busy ? null : _issue,
              child: Text(enabled ? 'New URL' : 'Create URL'),
            ),
            if (enabled) TextButton(onPressed: busy ? null : _disable, child: const Text('Turn off')),
          ]),
          if (signals.isNotEmpty) const Divider(height: 24),
          for (final s in signals.take(8))
            ListTile(
              dense: true,
              contentPadding: EdgeInsets.zero,
              title: Text('${s['action']} · ${s['status']}', style: const TextStyle(fontSize: 13)),
              subtitle: Text('${s['detail']}', style: const TextStyle(fontSize: 11)),
            ),
        ]),
      ),
    );
  }
}
