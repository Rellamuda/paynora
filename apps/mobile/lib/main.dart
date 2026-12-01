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
  // OPay-style security auto-logout with a comfortable 3-minute inactivity window
  static const Duration _inactivityTimeout = Duration(minutes: 3);

  final GlobalKey<NavigatorState> _navigatorKey = GlobalKey<NavigatorState>();
  final ApiService _api = ApiService();
  Timer? _inactivityTimer;
  DateTime? _pausedAt;
  bool _lockingSession = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _resetInactivityTimer();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _inactivityTimer?.cancel();
    super.dispose();
  }

  void _resetInactivityTimer() {
    _inactivityTimer?.cancel();
    _inactivityTimer = Timer(_inactivityTimeout, _handleSessionTimeout);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused || state == AppLifecycleState.hidden) {
      _pausedAt = DateTime.now();
      _inactivityTimer?.cancel();
    } else if (state == AppLifecycleState.resumed) {
      final pausedAt = _pausedAt;
      _pausedAt = null;
      if (pausedAt != null && DateTime.now().difference(pausedAt) >= _inactivityTimeout) {
        _handleSessionTimeout();
      } else {
        _resetInactivityTimer();
      }
    }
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
      _lockingSession = false;
      _resetInactivityTimer();
    }
  }

  @override
  Widget build(BuildContext context) {
    return Listener(
      behavior: HitTestBehavior.translucent,
      onPointerDown: (_) => _resetInactivityTimer(),
      onPointerMove: (_) => _resetInactivityTimer(),
      child: ValueListenableBuilder<ThemeMode>(
        valueListenable: ThemeNotifier.instance,
        builder: (context, themeMode, _) {
          return MaterialApp(
            navigatorKey: _navigatorKey,
            title: 'SendMoni',
            debugShowCheckedModeBanner: false,
            theme: PayNoraThemes.lightTheme,
            darkTheme: PayNoraThemes.darkTheme,
            themeMode: themeMode,
            home: const AuthGate(),
          );
        },
      ),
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
  bool _checking = true;
  bool _loggedIn = false;

  @override
  void initState() {
    super.initState();
    _checkAuth();
  }

  Future<void> _checkAuth() async {
    final token = await _api.getAuthToken();
    if (token == null || token.isEmpty) {
      if (mounted) {
        setState(() {
          _loggedIn = false;
          _checking = false;
        });
      }
      return;
    }

    // Verify stored token is still valid on the server (avoid showing blank 0.00 on 401)
    try {
      await _api.getUserProfile();
      if (mounted) {
        setState(() {
          _loggedIn = true;
          _checking = false;
        });
      }
      return;
    } catch (e) {
      int? statusCode;
      try {
        statusCode = (e as dynamic).response?.statusCode as int?;
      } catch (_) {}

      if (statusCode == 401) {
        // Silently refresh session using saved credentials if available
        final creds = await _api.getSavedCredentials();
        final savedEmail = creds['email'] ?? '';
        final savedPass = creds['password'] ?? '';
        if (savedEmail.isNotEmpty && savedPass.isNotEmpty) {
          try {
            await _api.login(savedEmail, savedPass);
            if (mounted) {
              setState(() {
                _loggedIn = true;
                _checking = false;
              });
            }
            return;
          } catch (_) {}
        }
        await _api.logout();
        if (mounted) {
          setState(() {
            _loggedIn = false;
            _checking = false;
          });
        }
        return;
      }

      // Network offline: keep logged in so user can retry on Home
      if (mounted) {
        setState(() {
          _loggedIn = true;
          _checking = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_checking) {
      return const Scaffold(
        body: Center(
          child: CircularProgressIndicator(color: PayNoraColors.brandSecondary),
        ),
      );
    }
    return _loggedIn ? const MainNavigationShell() : const LoginScreen();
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
