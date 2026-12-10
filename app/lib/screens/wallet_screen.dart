import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import '../widgets/funding_card.dart';

class WalletScreen extends StatefulWidget {
  const WalletScreen({super.key});

  @override
  State<WalletScreen> createState() => _WalletScreenState();
}

class _WalletScreenState extends State<WalletScreen> {
  bool seeding = false;
  String? message;

  @override
  Widget build(BuildContext context) {
    final portfolio = context.watch<PortfolioState>();
    final botAllocs = portfolio.wallet.where((a) => a['type'] == 'bot_allocation').toList();

    return Scaffold(
      appBar: AppBar(title: const Text('SMART-Wallet')),
      body: RefreshIndicator(
        onRefresh: portfolio.refresh,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('Available cash', style: TextStyle(color: TradeosColors.textMuted)),
                    const SizedBox(height: 6),
                    Text(
                      '${portfolio.availableCash} USDT',
                      style: tabular(const TextStyle(fontSize: 28, fontWeight: FontWeight.w800)),
                    ),
                    const SizedBox(height: 8),
                    Text(
                      'Deployed ${portfolio.allocatedTotal} USDT',
                      style: tabular(const TextStyle(color: TradeosColors.textMuted)),
                    ),
                    const SizedBox(height: 12),
                    const Text(
                      'Ledger balances are derived from double-entry records. '
                      'Demo seed is a bookkeeping credit only.',
                      style: TextStyle(color: TradeosColors.textMuted, fontSize: 12),
                    ),
                    const SizedBox(height: 16),
                    ElevatedButton(
                      onPressed: seeding
                          ? null
                          : () async {
                              setState(() {
                                seeding = true;
                                message = null;
                              });
                              try {
                                await portfolio.seedCash('10000');
                                setState(() => message = 'Seeded 10,000 USDT (demo ledger only).');
                              } catch (e) {
                                setState(() => message = e.toString());
                              } finally {
                                setState(() => seeding = false);
                              }
                            },
                      child: seeding
                          ? const SizedBox(
                              width: 18,
                              height: 18,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : const Text('Seed demo cash (DEBUG)'),
                    ),
                    if (message != null) ...[
                      const SizedBox(height: 8),
                      Text(message!, style: const TextStyle(fontSize: 12, color: TradeosColors.profit)),
                    ],
                  ],
                ),
              ),
            ),
            const SizedBox(height: 16),
            const FundingCard(),
            const SizedBox(height: 16),
            const Text('Per-bot allocation', style: TextStyle(fontWeight: FontWeight.w700)),
            const SizedBox(height: 8),
            if (botAllocs.isEmpty)
              const Text('No capital deployed to bots yet.',
                  style: TextStyle(color: TradeosColors.textMuted)),
            ...botAllocs.map(
              (a) => Card(
                child: ListTile(
                  title: Text('Bot ${a['label']}'),
                  trailing: Text(
                    '${a['balance']} ${a['asset']}',
                    style: tabular(const TextStyle(fontWeight: FontWeight.w600)),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
