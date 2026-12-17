import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import 'screens/home_shell.dart';
import 'screens/login_screen.dart';
import 'services/auth_state.dart';
import 'services/portfolio_state.dart';
import 'services/preferences_state.dart';
import 'theme/tokens.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const TradeosApp());
}

class TradeosApp extends StatelessWidget {
  const TradeosApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MultiProvider(
      providers: [
        ChangeNotifierProvider(create: (_) => AuthState()..bootstrap()),
        ChangeNotifierProxyProvider<AuthState, PortfolioState>(
          create: (ctx) => PortfolioState(ctx.read<AuthState>()),
          update: (_, auth, prev) => prev ?? PortfolioState(auth),
        ),
        ChangeNotifierProxyProvider<AuthState, PreferencesState>(
          create: (ctx) => PreferencesState(ctx.read<AuthState>()),
          update: (_, auth, prev) => (prev ?? PreferencesState(auth))..onAuthChanged(),
        ),
      ],
      child: Builder(
        builder: (context) {
          // Rebuild everything when preferences change (e.g. decimal places)
          context.watch<PreferencesState>();
          final mq = MediaQuery.maybeOf(context);
          final reduce = mq?.disableAnimations ?? false;
          return MaterialApp(
            title: 'TRADΞOS',
            debugShowCheckedModeBanner: false,
            theme: TradeosTheme.dark(reduceMotion: reduce),
            home: const _Root(),
          );
        },
      ),
    );
  }
}

class _Root extends StatelessWidget {
  const _Root();

  @override
  Widget build(BuildContext context) {
    final auth = context.watch<AuthState>();
    if (auth.loading) {
      return const Scaffold(
        body: Center(child: CircularProgressIndicator()),
      );
    }
    if (!auth.isAuthenticated) {
      return const LoginScreen();
    }
    return const HomeShell();
  }
}
