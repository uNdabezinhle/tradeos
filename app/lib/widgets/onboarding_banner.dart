import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../theme/tokens.dart';

/// First-run product honesty banner for design partners.
class OnboardingBanner extends StatefulWidget {
  const OnboardingBanner({super.key});

  @override
  State<OnboardingBanner> createState() => _OnboardingBannerState();
}

class _OnboardingBannerState extends State<OnboardingBanner> {
  bool _show = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final prefs = await SharedPreferences.getInstance();
    final dismissed = prefs.getBool('onboarding_dismissed') ?? false;
    if (mounted) setState(() => _show = !dismissed);
  }

  Future<void> _dismiss() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setBool('onboarding_dismissed', true);
    if (mounted) setState(() => _show = false);
  }

  @override
  Widget build(BuildContext context) {
    if (!_show) return const SizedBox.shrink();
    return Card(
      color: TradeosColors.surfaceAlt,
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Expanded(
                  child: Text(
                    'Welcome — shadow first',
                    style: TextStyle(fontWeight: FontWeight.w700),
                  ),
                ),
                IconButton(
                  onPressed: _dismiss,
                  icon: const Icon(Icons.close, size: 18),
                  tooltip: 'Dismiss',
                ),
              ],
            ),
            const Text(
              '1. Seed demo cash in Wallet (bookkeeping only — we never hold funds).\n'
              '2. Create a SHADOW bot — real rules, synthetic fills, no money at risk.\n'
              '3. Run Backtest (always labelled SIMULATED).\n'
              '4. Watch equity and trade reasons. Strategies can lose money.\n\n'
              'TRADΞOS does not guarantee returns. We sell execution discipline, not alpha.',
              style: TextStyle(color: TradeosColors.textMuted, fontSize: 12, height: 1.4),
            ),
          ],
        ),
      ),
    );
  }
}
