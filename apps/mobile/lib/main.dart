import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'screens/home_screen.dart';
import 'screens/send_screen.dart';
import 'screens/wallets_screen.dart';
import 'screens/ai_screen.dart';
import 'screens/settings_screen.dart';
import 'screens/login_screen.dart';
import 'services/api_service.dart';
import 'theme/design_tokens.dart';

void main() {
  runApp(const ProviderScope(child: PayNoraApp()));
}

class PayNoraApp extends StatefulWidget {
  const PayNoraApp({super.key});

  @override
  State<PayNoraApp> createState() => _PayNoraAppState();
}

class _PayNoraAppState extends State<PayNoraApp> with WidgetsBindingObserver {
  // Banking-grade security: auto-logout after 2 minutes of inactivity or backgrounding
  static const Duration _inactivityTimeout = Duration(minutes: 2);

  final GlobalKey<NavigatorState> _navigatorKey = GlobalKey<NavigatorState>();
  final ApiService _api = ApiService();
  Timer? _watchdogTimer;
  DateTime _lastActivity = DateTime.now();
  bool _lockingSession = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _lastActivity = DateTime.now();
    // Periodic 5-second watchdog is resilient against Android timer throttling
    _watchdogTimer = Timer.periodic(const Duration(seconds: 5), (_) => _checkInactivity());
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _watchdogTimer?.cancel();
    super.dispose();
  }

  void _recordActivity() {
    _lastActivity = DateTime.now();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      _checkInactivity();
    }
  }

  Future<void> _checkInactivity() async {
    if (_lockingSession) return;
    if (DateTime.now().difference(_lastActivity) < _inactivityTimeout) return;
    await _handleSessionTimeout();
  }

  Future<void> _handleSessionTimeout() async {
    if (_lockingSession) return;
    _lockingSession = true;
    try {
      final token = await _api.getAuthToken();
      if (token == null || token.isEmpty) {
        // Already on LoginScreen — nothing to lock
        return;
      }
      await _api.logout();
      _navigatorKey.currentState?.pushAndRemoveUntil(
        MaterialPageRoute(builder: (_) => const LoginScreen(sessionTimedOut: true)),
        (route) => false,
      );
    } catch (_) {
      // Ignore errors during background lock check
    } finally {
      _lastActivity = DateTime.now();
      _lockingSession = false;
    }
  }

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder<ThemeMode>(
      valueListenable: ThemeNotifier.instance,
      builder: (context, themeMode, _) {
        return MaterialApp(
          navigatorKey: _navigatorKey,
          title: 'SendMoni',
          debugShowCheckedModeBanner: false,
          theme: PayNoraThemes.lightTheme,
          darkTheme: PayNoraThemes.darkTheme,
          themeMode: themeMode,
          builder: (context, child) {
            return Listener(
              behavior: HitTestBehavior.translucent,
              onPointerDown: (_) => _recordActivity(),
              onPointerMove: (_) => _recordActivity(),
              onPointerUp: (_) => _recordActivity(),
              child: child ?? const SizedBox.shrink(),
            );
          },
          home: const AuthGate(),
        );
      },
    );
  }
}

class AuthGate extends StatefulWidget {
  const AuthGate({super.key});

  @override
  State<AuthGate> createState() => _AuthGateState();
}

class _AuthGateState extends State<AuthGate> {
  final ApiService _api = ApiService();
  bool _ready = false;

  @override
  void initState() {
    super.initState();
    _forceFreshAuthOnLaunch();
  }

  Future<void> _forceFreshAuthOnLaunch() async {
    // Banking security: every cold relaunch always clears active session token and opens Auth screen
    // (saved credentials stay encrypted in FlutterSecureStorage for quick sign-in).
    try {
      await _api.logout();
    } catch (_) {}
    if (mounted) {
      setState(() => _ready = true);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!_ready) {
      return const Scaffold(
        body: Center(
          child: CircularProgressIndicator(color: PayNoraColors.brandSecondary),
        ),
      );
    }
    return const LoginScreen();
  }
}

class MainNavigationShell extends StatefulWidget {
  const MainNavigationShell({super.key});

  @override
  State<MainNavigationShell> createState() => _MainNavigationShellState();
}

class _MainNavigationShellState extends State<MainNavigationShell> {
  int _currentIndex = 0;

  late final List<Widget> _screens;

  @override
  void initState() {
    super.initState();
    _screens = [
      HomeScreen(onNavigateTab: (idx) => setState(() => _currentIndex = idx)),
      const SendScreen(),
      const WalletsScreen(),
      const AIScreen(),
      const SettingsScreen(),
    ];
  }

  @override
  Widget build(BuildContext context) {
    final isDark = ThemeNotifier.instance.isDarkMode;

    return Scaffold(
      body: IndexedStack(
        index: _currentIndex,
        children: _screens,
      ),
      bottomNavigationBar: BottomNavigationBar(
        currentIndex: _currentIndex,
        onTap: (index) => setState(() => _currentIndex = index),
        type: BottomNavigationBarType.fixed,
        backgroundColor: isDark ? PayNoraColors.darkSurface : Colors.white,
        selectedItemColor: PayNoraColors.brandSecondary,
        unselectedItemColor: isDark ? PayNoraColors.darkTextSecondary : Colors.black45,
        selectedLabelStyle: const TextStyle(fontWeight: FontWeight.w800, fontSize: 11),
        unselectedLabelStyle: const TextStyle(fontSize: 11, fontWeight: FontWeight.w500),
        items: const [
          BottomNavigationBarItem(icon: Icon(Icons.home_filled), label: 'Home'),
          BottomNavigationBarItem(icon: Icon(Icons.send_rounded), label: 'Send'),
          BottomNavigationBarItem(icon: Icon(Icons.account_balance_wallet_rounded), label: 'Wallets'),
          BottomNavigationBarItem(icon: Icon(Icons.auto_awesome), label: 'Nora AI'),
          BottomNavigationBarItem(icon: Icon(Icons.tune_rounded), label: 'Vault'),
        ],
      ),
    );
  }
}
