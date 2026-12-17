import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/auth_state.dart';
import '../services/portfolio_state.dart';
import '../services/preferences_state.dart';
import '../theme/format.dart';
import '../theme/tokens.dart';
import '../widgets/error_banner.dart';
import '../widgets/mode_badge.dart';
import '../widgets/onboarding_banner.dart';
import '../widgets/partner_checklist.dart';
import '../widgets/pnl_text.dart';
import 'alerts_screen.dart';
import 'bot_compare_screen.dart';
import 'bot_detail_screen.dart';
import 'premium_screen.dart';

class PortfolioScreen extends StatelessWidget {
  const PortfolioScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final portfolio = context.watch<PortfolioState>();
    final auth = context.watch<AuthState>();
    return Scaffold(
      appBar: AppBar(
        title: const Text('Portfolio'),
        actions: [
          IconButton(
            tooltip: 'Alerts',
            onPressed: () => Navigator.of(context).push(
              MaterialPageRoute(builder: (_) => const AlertsScreen()),
            ),
            icon: Badge(
              isLabelVisible: portfolio.unreadAlerts > 0,
              label: Text('${portfolio.unreadAlerts > 99 ? '99+' : portfolio.unreadAlerts}'),
              child: const Icon(Icons.notifications_outlined),
            ),
          ),
          IconButton(
            tooltip: 'Luno vs Binance price gap',
            onPressed: () => Navigator.of(context).push(
              MaterialPageRoute(builder: (_) => const PremiumScreen()),
            ),
            icon: const Icon(Icons.compare_arrows),
          ),
          IconButton(
            tooltip: 'Compare bots',
            onPressed: () => Navigator.of(context).push(
              MaterialPageRoute(builder: (_) => const BotCompareScreen()),
            ),
            icon: const Icon(Icons.leaderboard_outlined),
          ),
          IconButton(
            tooltip: 'Refresh',
            onPressed: portfolio.refresh,
            icon: const Icon(Icons.refresh),
          ),
          IconButton(
            tooltip: 'Sign out',
            onPressed: () => auth.logout(),
            icon: const Icon(Icons.logout),
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: portfolio.refresh,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            const OnboardingBanner(),
            const SizedBox(height: 12),
            const PartnerChecklist(),
            const SizedBox(height: 12),
            _SummaryCard(portfolio: portfolio),
            const SizedBox(height: 16),
            if (portfolio.error != null)
              Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: ErrorBanner(
                  portfolio.error,
                  onRetry: portfolio.refresh,
                ),
              ),
            if (portfolio.loading && portfolio.bots.isEmpty)
              const Center(child: Padding(
                padding: EdgeInsets.all(32),
                child: CircularProgressIndicator(),
              )),
            if (!portfolio.loading && portfolio.bots.isEmpty)
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(20),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text('No bots yet', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 16)),
                      const SizedBox(height: 8),
                      const Text(
                        'Create a SHADOW bot to validate a strategy without risking money. '
                        'Mode labels always show whether a figure is simulated, shadow, or live.',
                        style: TextStyle(color: TradeosColors.textMuted, height: 1.4),
                      ),
                      const SizedBox(height: 12),
                      Text(
                        double.tryParse(portfolio.availableCash) == 0
                            ? 'Tip: open Wallet and seed demo cash first.'
                            : 'Tap + New bot when you are ready.',
                        style: const TextStyle(color: TradeosColors.accent, fontSize: 13),
                      ),
                    ],
                  ),
                ),
              ),
            ...portfolio.bots.map((b) => _BotTile(bot: b)),
            const SizedBox(height: 80),
          ],
        ),
      ),
    );
  }
}

class _SummaryCard extends StatelessWidget {
  const _SummaryCard({required this.portfolio});
  final PortfolioState portfolio;

  @override
  Widget build(BuildContext context) {
    final prefs = context.watch<PreferencesState>();
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('SMART-Wallet', style: TextStyle(color: TradeosColors.textMuted)),
            const SizedBox(height: 8),
            Row(
              children: [
                Expanded(
                  child: _metric('Available', fmtAmount(portfolio.availableCash), 'USDT',
                      sub: prefs.zar(portfolio.availableCash)),
                ),
                Expanded(
                  child: _metric('Deployed', fmtAmount(portfolio.allocatedTotal), 'USDT',
                      sub: prefs.zar(portfolio.allocatedTotal)),
                ),
                Expanded(
                  child: _metric('Bots', '${portfolio.bots.length}', ''),
                ),
              ],
            ),
            const SizedBox(height: 8),
            const Text(
              'Mode labels are always shown. Past results are not forecasts.',
              style: TextStyle(color: TradeosColors.textMuted, fontSize: 11),
            ),
          ],
        ),
      ),
    );
  }

  Widget _metric(String label, String value, String unit, {String? sub}) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: const TextStyle(color: TradeosColors.textMuted, fontSize: 12)),
        const SizedBox(height: 4),
        Text(
          unit.isEmpty ? value : '$value $unit',
          style: tabular(const TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
        ),
        if (sub != null)
          Text(sub, style: tabular(const TextStyle(color: TradeosColors.textMuted, fontSize: 11))),
      ],
    );
  }
}

class _BotTile extends StatelessWidget {
  const _BotTile({required this.bot});
  final Map<String, dynamic> bot;

  @override
  Widget build(BuildContext context) {
    final mode = (bot['execution_mode'] ?? 'shadow').toString();
    final status = (bot['status'] ?? '').toString();
    final equity = double.tryParse('${bot['equity'] ?? bot['allocation'] ?? 0}') ?? 0;
    final alloc = double.tryParse('${bot['allocation'] ?? 0}') ?? 0;
    final ret = alloc == 0 ? 0.0 : ((equity - alloc) / alloc) * 100;
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: ListTile(
        onTap: () {
          Navigator.of(context).push(
            MaterialPageRoute(builder: (_) => BotDetailScreen(botId: bot['id'].toString(), initial: bot)),
          );
        },
        title: Row(
          children: [
            Expanded(child: Text(bot['name']?.toString() ?? 'Bot', overflow: TextOverflow.ellipsis)),
            ModeBadge(mode, compact: true),
          ],
        ),
        subtitle: Text(
          '${bot['symbol']} · ${bot['strategy_key']} · $status',
          style: const TextStyle(color: TradeosColors.textMuted, fontSize: 12),
        ),
        trailing: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          crossAxisAlignment: CrossAxisAlignment.end,
          children: [
            Text(
              equity.toStringAsFixed(2),
              style: tabular(const TextStyle(fontWeight: FontWeight.w600)),
            ),
            PnlText(ret, suffix: '%', style: const TextStyle(fontSize: 12)),
          ],
        ),
      ),
    );
  }
}
