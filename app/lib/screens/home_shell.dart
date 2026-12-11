import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/auth_state.dart';
import '../services/feed_socket.dart';
import '../services/portfolio_state.dart';
import '../services/push_service.dart';
import '../theme/tokens.dart';
import 'alerts_screen.dart';
import 'backtest_screen.dart';
import 'create_bot_wizard.dart';
import 'marketplace_screen.dart';
import 'portfolio_screen.dart';
import 'settings_screen.dart';
import 'wallet_screen.dart';

class HomeShell extends StatefulWidget {
  const HomeShell({super.key});

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  int _index = 0;
  FeedSocket? _feed;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      final portfolio = context.read<PortfolioState>();
      final messenger = ScaffoldMessenger.of(context);
      final navigator = Navigator.of(context);
      await portfolio.refresh();
      portfolio.refreshUnread();
      if (!mounted) return;
      final auth = context.read<AuthState>();
      PushService.register(auth.api);
      _feed = FeedSocket(auth.api);
      _feed!.events.listen((event) {
        if (event['type'] == 'bot.tick') {
          portfolio.refresh();
        } else if (event['type'] == 'notification') {
          portfolio.refreshUnread();
          messenger.showSnackBar(SnackBar(
            content: Text('${event['title']}'),
            action: SnackBarAction(
              label: 'View',
              onPressed: () => navigator.push(MaterialPageRoute(builder: (_) => const AlertsScreen())),
            ),
          ));
        }
      });
      _feed!.connect();
    });
  }

  @override
  void dispose() {
    _feed?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final pages = [
      const PortfolioScreen(),
      const MarketplaceScreen(),
      const WalletScreen(),
      const BacktestScreen(),
      const SettingsScreen(),
    ];
    return Scaffold(
      body: pages[_index],
      bottomNavigationBar: NavigationBar(
        backgroundColor: TradeosColors.surface,
        selectedIndex: _index,
        onDestinationSelected: (i) => setState(() => _index = i),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.dashboard_outlined), label: 'Portfolio'),
          NavigationDestination(icon: Icon(Icons.groups_outlined), label: 'Community'),
          NavigationDestination(icon: Icon(Icons.account_balance_wallet_outlined), label: 'Wallet'),
          NavigationDestination(icon: Icon(Icons.science_outlined), label: 'Backtest'),
          NavigationDestination(icon: Icon(Icons.settings_outlined), label: 'Settings'),
        ],
      ),
      floatingActionButton: _index == 0
          ? FloatingActionButton.extended(
              onPressed: () async {
                await Navigator.of(context).push(
                  MaterialPageRoute(builder: (_) => const CreateBotWizard()),
                );
                if (mounted) context.read<PortfolioState>().refresh();
              },
              icon: const Icon(Icons.add),
              label: const Text('New bot'),
            )
          : null,
    );
  }
}
