import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../services/api_service.dart';
import '../services/receipt_pdf_service.dart';
import '../theme/design_tokens.dart';

/// Bills & Utilities (Nigeria Only): Airtime, Mobile Data, and Electricity tokens.
/// Uses live backend network verification (ported-number safe) and live Flutterwave meter validation.
class BillsScreen extends StatefulWidget {
  final int initialTab;
  final bool initialIntlAirtime;
  const BillsScreen({super.key, this.initialTab = 0, this.initialIntlAirtime = false});

  @override
  State<BillsScreen> createState() => _BillsScreenState();
}

class _BillsScreenState extends State<BillsScreen> with SingleTickerProviderStateMixin {
  late final TabController _tabs;
  final ApiService _api = ApiService();

  String _country = 'NG';
  bool _profileLoaded = false;
  final String _symbol = '₦';

  // Shared
  List<Map<String, String>> _operators = [
    {'name': 'MTN Nigeria', 'code': 'MTN', 'icon': '🟡'},
    {'name': 'Airtel Nigeria', 'code': 'AIRTEL', 'icon': '🔴'},
    {'name': 'Globacom (Glo)', 'code': 'GLO', 'icon': '🟢'},
    {'name': '9mobile', 'code': '9MOBILE', 'icon': '🟢'},
  ];
  List<Map<String, String>> _dataOperators = [
    {'name': 'MTN Nigeria', 'code': 'MTN', 'icon': '🟡'},
    {'name': 'Airtel Nigeria', 'code': 'AIRTEL', 'icon': '🔴'},
    {'name': 'Globacom (Glo + SME)', 'code': 'GLO', 'icon': '🟢'},
    {'name': '9mobile (Data + SME)', 'code': '9MOBILE', 'icon': '🟢'},
    {'name': 'Smile 4G LTE (Data & Voice)', 'code': 'SMILE', 'icon': '🟣'},
    {'name': 'Spectranet 4G Broadband', 'code': 'SPECTRANET', 'icon': '🔵'},
  ];
  bool _busy = false;

  // Airtime
  String? _airOperator;
  String? _airOperatorName;
  String? _airOperatorIcon;
  bool _airVerified = false;
  bool? _airPorted;
  String? _airDetectMsg;
  bool _airDetecting = false;
  Timer? _airDebounce;
  final _airPhone = TextEditingController();
  final _airAmount = TextEditingController();

  // Data
  String? _dataOperator;
  String? _dataOperatorName;
  String? _dataOperatorIcon;
  bool _dataVerified = false;
  bool? _dataPorted;
  String? _dataDetectMsg;
  bool _dataDetecting = false;
  Timer? _dataDebounce;
  final _dataPhone = TextEditingController();
  List<dynamic> _plans = [];
  Map<String, dynamic>? _selectedPlan;
  String _dataCategory = 'All';
  static const List<String> _dataCategories = [
    'All',
    'Hot',
    'SME',
    'Daily',
    'Weekly',
    'Monthly',
    'Night',
    'Broadband',
    'XtraValue',
  ];

  // Electricity (Live utility validation — no hardcoded mock names)
  List<dynamic> _discos = [];
  String? _manualDisco;
  String? _disco;
  String? _discoName;
  String _meterType = 'PREPAID';
  final _meterNo = TextEditingController();
  final _powerAmount = TextEditingController();
  Map<String, dynamic>? _meterInfo;
  String? _meterError;
  bool _validating = false;
  Timer? _meterDebounce;

  // International Airtime
  bool _isIntlAirtime = false;
  List<dynamic> _intlCountries = [];
  Map<String, dynamic>? _selectedIntlCountry;
  List<dynamic> _intlProductTypes = [];
  String _selectedIntlProductTypeId = '1';
  List<dynamic> _intlOperators = [];
  Map<String, dynamic>? _selectedIntlOperator;
  List<dynamic> _intlVariations = [];
  Map<String, dynamic>? _selectedIntlVariation;
  bool _loadingIntl = false;
  final _intlPhone = TextEditingController();

  // Cable TV (DStv, GOtv, StarTimes, Showmax)
  List<dynamic> _tvProviders = [
    {'id': 'dstv', 'name': 'DStv Subscription', 'short_name': 'DStv', 'requires_smartcard': true, 'label': 'Smartcard / IUC Number', 'icon': '📺'},
    {'id': 'gotv', 'name': 'GOtv Payment', 'short_name': 'GOtv', 'requires_smartcard': true, 'label': 'GOtv IUC Number', 'icon': '📡'},
    {'id': 'startimes', 'name': 'StarTimes Subscription', 'short_name': 'StarTimes', 'requires_smartcard': true, 'label': 'Smartcard / eWallet Number', 'icon': '⭐'},
    {'id': 'showmax', 'name': 'Showmax', 'short_name': 'Showmax', 'requires_smartcard': false, 'label': 'Subscriber Phone Number', 'icon': '🎬'},
  ];
  String _tvServiceId = 'dstv';
  List<dynamic> _tvBouquets = [];
  Map<String, dynamic>? _selectedTvBouquet;
  bool _loadingTvBouquets = false;
  final _tvSmartcard = TextEditingController();
  Map<String, dynamic>? _tvVerifiedInfo;
  String? _tvVerifyError;
  bool _verifyingTv = false;
  Timer? _tvDebounce;

  // Education Exam PINs (WAEC, WAEC Registration, JAMB)
  List<dynamic> _eduServices = [
    {'id': 'waec', 'name': 'WAEC Result Checker PIN', 'short_name': 'WAEC Result', 'requires_profile_verify': false, 'icon': '🎓'},
    {'id': 'waec-registration', 'name': 'WAEC Registration PIN', 'short_name': 'WAEC Reg', 'requires_profile_verify': false, 'icon': '📝'},
    {'id': 'jamb', 'name': 'JAMB PIN Vending (UTME & DE)', 'short_name': 'JAMB PIN', 'requires_profile_verify': true, 'icon': '🏛️'},
  ];
  String _eduServiceId = 'waec';
  List<dynamic> _eduVariations = [];
  Map<String, dynamic>? _selectedEduVariation;
  bool _loadingEduVariations = false;
  int _eduQuantity = 1;
  final _eduPhone = TextEditingController();
  final _jambProfileCtrl = TextEditingController();
  Map<String, dynamic>? _jambVerifiedInfo;
  String? _jambVerifyError;
  bool _verifyingJamb = false;
  Timer? _jambDebounce;

  @override
  void initState() {
    super.initState();
    _isIntlAirtime = widget.initialIntlAirtime;
    _tabs = TabController(length: 5, vsync: this, initialIndex: widget.initialTab.clamp(0, 4));
    _initUserCountryAndCatalog();
  }

  @override
  void dispose() {
    _airDebounce?.cancel();
    _dataDebounce?.cancel();
    _meterDebounce?.cancel();
    _tvDebounce?.cancel();
    _jambDebounce?.cancel();
    _tabs.dispose();
    _airPhone.dispose();
    _airAmount.dispose();
    _dataPhone.dispose();
    _meterNo.dispose();
    _powerAmount.dispose();
    _intlPhone.dispose();
    _tvSmartcard.dispose();
    _eduPhone.dispose();
    _jambProfileCtrl.dispose();
    super.dispose();
  }

  Future<void> _initUserCountryAndCatalog() async {
    try {
      final profile = await _api.getUserProfile();
      final cIso = (profile['country_iso'] ?? 'NG').toString().toUpperCase();
      final pPhone = (profile['phone'] ?? '').toString();
      if (mounted) {
        setState(() {
          _country = cIso;
          _profileLoaded = true;
          if (cIso != 'NG') _isIntlAirtime = true;
          if (pPhone.isNotEmpty && _eduPhone.text.isEmpty) _eduPhone.text = pPhone;
        });
      }
    } catch (_) {
      if (mounted) setState(() => _profileLoaded = true);
    }
    _loadIntlCountries();
    if (_country == 'NG') {
      await _loadCatalog();
      _loadTvBouquets(_tvServiceId);
      _loadEduVariations(_eduServiceId);
    }
  }

  Future<void> _loadCatalog() async {
    try {
      final ops = await _api.getBillOperators('NG');
      final dataOps = await _api.getDataOperators('NG');
      final discos = await _api.getElectricityProviders('NG');
      final tvProvs = await _api.getTvProviders();
      final eduSvcs = await _api.getEducationServices();
      if (mounted) {
        setState(() {
          if (ops.isNotEmpty) {
            _operators = ops
                .map((e) => {
                      'name': '${e['name']}',
                      'code': '${e['code']}',
                      'icon': '${e['icon'] ?? '📶'}',
                    })
                .toList();
          }
          if (dataOps.isNotEmpty) {
            _dataOperators = dataOps
                .map((e) => {
                      'name': '${e['name']}',
                      'code': '${e['code']}',
                      'icon': '${e['icon'] ?? '📶'}',
                    })
                .toList();
          }
          _discos = discos;
          if (tvProvs.isNotEmpty) _tvProviders = tvProvs;
          if (eduSvcs.isNotEmpty) _eduServices = eduSvcs;
        });
      }
    } catch (_) {}
  }

  // ---------- Live Backend Mobile Network Detection (Ported-Number Safe) ----------
  Future<void> _detectNetworkRemote({
    required String rawPhone,
    required void Function(Map<String, dynamic> res) onResult,
    required void Function(bool loading) onLoading,
  }) async {
    final digits = rawPhone.replaceAll(RegExp(r'\D'), '');
    if (digits.length < 10) return;
    onLoading(true);
    try {
      final res = await _api.detectOperator(rawPhone.trim(), 'NG');
      if (!mounted) return;
      onResult(res);
    } catch (e) {
      if (!mounted) return;
      onResult({
        'detected': false,
        'verified': false,
        'message': _errMsg(e),
      });
    } finally {
      if (mounted) onLoading(false);
    }
  }

  void _onAirPhoneChanged(String val) {
    _airDebounce?.cancel();
    final digits = val.replaceAll(RegExp(r'\D'), '');
    if (digits.length < 10) {
      setState(() {
        _airOperator = null;
        _airOperatorName = null;
        _airOperatorIcon = null;
        _airVerified = false;
        _airPorted = null;
        _airDetectMsg = null;
        _airDetecting = false;
      });
      return;
    }
    _airDebounce = Timer(const Duration(milliseconds: 350), () {
      _detectNetworkRemote(
        rawPhone: val,
        onLoading: (l) => setState(() => _airDetecting = l),
        onResult: (res) {
          setState(() {
            if (res['detected'] == true) {
              _airOperator = res['operator_code']?.toString();
              _airOperatorName = res['operator_name']?.toString();
              _airOperatorIcon = res['icon']?.toString() ?? '📶';
              _airVerified = res['verified'] == true;
              _airPorted = res['ported'] is bool ? res['ported'] as bool : null;
              _airDetectMsg = res['message']?.toString();
            } else {
              _airOperator = null;
              _airOperatorName = null;
              _airVerified = false;
              _airPorted = null;
              _airDetectMsg = res['message']?.toString() ?? 'Could not auto-detect network. Tap Change to select.';
            }
          });
        },
      );
    });
  }

  void _onDataPhoneChanged(String val) {
    _dataDebounce?.cancel();
    final digits = val.replaceAll(RegExp(r'\D'), '');
    if (digits.length < 10) {
      setState(() {
        _dataOperator = null;
        _dataOperatorName = null;
        _dataOperatorIcon = null;
        _dataVerified = false;
        _dataPorted = null;
        _dataDetectMsg = null;
        _dataDetecting = false;
        _plans = [];
        _selectedPlan = null;
      });
      return;
    }
    _dataDebounce = Timer(const Duration(milliseconds: 350), () {
      _detectNetworkRemote(
        rawPhone: val,
        onLoading: (l) => setState(() => _dataDetecting = l),
        onResult: (res) {
          final prevOp = _dataOperator;
          setState(() {
            if (res['detected'] == true) {
              _dataOperator = res['operator_code']?.toString();
              _dataOperatorName = res['operator_name']?.toString();
              _dataOperatorIcon = res['icon']?.toString() ?? '📶';
              _dataVerified = res['verified'] == true;
              _dataPorted = res['ported'] is bool ? res['ported'] as bool : null;
              _dataDetectMsg = res['message']?.toString();
            } else {
              _dataOperator = null;
              _dataOperatorName = null;
              _dataVerified = false;
              _dataPorted = null;
              _dataDetectMsg = res['message']?.toString() ?? 'Could not auto-detect network. Tap Change to select.';
            }
          });
          if (_dataOperator != null && _dataOperator != prevOp) {
            _loadPlans(_dataOperator!);
          }
        },
      );
    });
  }

  Future<void> _pickNetworkManually({
    required void Function(String code, String name, String icon) onPicked,
  }) async {
    final isDark = ThemeNotifier.instance.isDarkMode;
    final picked = await showModalBottomSheet<Map<String, String>>(
      context: context,
      backgroundColor: isDark ? PayNoraColors.darkSurface : Colors.white,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(24))),
      builder: (ctx) => Padding(
        padding: const EdgeInsets.fromLTRB(20, 18, 20, 28),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('Select Current Mobile Network', style: TextStyle(fontSize: 17, fontWeight: FontWeight.w800)),
            const SizedBox(height: 4),
            const Text(
              'If this number was ported to another carrier, choose its current Nigerian network.',
              style: TextStyle(fontSize: 12, color: Colors.grey),
            ),
            const SizedBox(height: 14),
            ..._operators.map((op) => ListTile(
                  leading: Text(op['icon'] ?? '📶', style: const TextStyle(fontSize: 22)),
                  title: Text(op['name'] ?? '', style: const TextStyle(fontWeight: FontWeight.w700)),
                  trailing: const Icon(Icons.chevron_right),
                  onTap: () => Navigator.pop(ctx, op),
                )),
          ],
        ),
      ),
    );
    if (picked != null) {
      onPicked(picked['code']!, picked['name']!, picked['icon'] ?? '📶');
    }
  }

  Future<void> _loadPlans(String operatorCode) async {
    setState(() {
      _plans = [];
      _selectedPlan = null;
    });
    try {
      final plans = await _api.getDataPlans(operatorCode, 'NG');
      if (mounted) {
        setState(() {
          _plans = plans;
          if (plans.isNotEmpty) _selectedPlan = Map<String, dynamic>.from(plans.first as Map);
        });
      }
    } catch (e) {
      if (mounted) _snack(_errMsg(e));
    }
  }

  void _snack(String msg) => ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));

  bool _validNigerianPhone(String p) {
    final d = p.replaceAll(RegExp(r'\D'), '');
    return d.length == 11 || (d.startsWith('234') && d.length == 13);
  }

  String _errMsg(Object e) {
    try {
      final dyn = e as dynamic;
      final detail = dyn.response?.data?['detail'];
      if (detail != null) return '$detail';
    } catch (_) {}
    return 'Request failed. Please check your connection and try again.';
  }

  // ---------- Actions ----------
  Future<void> _buyAirtime() async {
    if (!_validNigerianPhone(_airPhone.text)) {
      return _snack('Enter a valid 11-digit Nigerian phone number (e.g. 0803 123 4567).');
    }
    if (_airOperator == null) {
      await _detectNetworkRemote(
        rawPhone: _airPhone.text,
        onLoading: (l) => setState(() => _airDetecting = l),
        onResult: (res) {
          if (res['detected'] == true) {
            _airOperator = res['operator_code']?.toString();
            _airOperatorName = res['operator_name']?.toString();
            _airOperatorIcon = res['icon']?.toString() ?? '📶';
            _airVerified = res['verified'] == true;
          }
        },
      );
    }
    if (_airOperator == null) {
      return _snack('Please verify or select the mobile network first.');
    }
    final amt = double.tryParse(_airAmount.text) ?? 0;
    if (amt < 50) return _snack('Minimum airtime amount is ₦50.');
    setState(() => _busy = true);
    try {
      final res = await _api.purchaseAirtime(
        phone: _airPhone.text.trim(),
        operatorCode: _airOperator!,
        amount: amt.toStringAsFixed(2),
        countryIso: 'NG',
      );
      final txId = '${res['transaction_id']}';
      final usedOp = '${res['operator'] ?? _airOperator}';
      final usedName = '${res['operator_name'] ?? _airOperatorName ?? usedOp}';
      _showReceipt(
        'Airtime Sent',
        [
          ['Verified Network', usedName],
          if (res['operator_corrected'] == true) ['Ported Check', 'Corrected automatically before purchase'],
          ['Phone', _airPhone.text],
          ['Amount', '$_symbol${res['amount']}'],
          if (res['wallet_balance_after'] != null) ['New Balance', '$_symbol${res['wallet_balance_after']}'],
          ['Reference', txId],
        ],
      );
    } catch (e) {
      _snack(_errMsg(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _buyData() async {
    final isSmile = _dataOperator == 'SMILE';
    final isSpectranet = _dataOperator == 'SPECTRANET';
    final rawDigits = _dataPhone.text.replaceAll(RegExp(r'\D'), '');
    if (isSmile) {
      if (rawDigits.length < 10) {
        return _snack('Enter a valid 10-digit Smile Account ID or 11-digit 07020 Smile phone number.');
      }
    } else if (!_validNigerianPhone(_dataPhone.text)) {
      return _snack(
        isSpectranet
            ? 'Enter a valid 11-digit Nigerian phone number to receive your Spectranet PIN.'
            : 'Enter a valid 11-digit Nigerian phone number (e.g. 0802 123 4567).',
      );
    }
    if (_dataOperator == null) {
      return _snack('Please verify or select the mobile/broadband network first.');
    }
    if (_selectedPlan == null) return _snack('Select a data plan.');
    setState(() => _busy = true);
    try {
      final res = await _api.purchaseData(
        phone: _dataPhone.text.trim(),
        operatorCode: _dataOperator!,
        planId: '${_selectedPlan!['id']}',
        amount: '${_selectedPlan!['amount']}',
        countryIso: 'NG',
      );
      final txId = '${res['transaction_id']}';
      final usedOp = '${res['operator'] ?? _dataOperator}';
      final usedName = '${res['operator_name'] ?? _dataOperatorName ?? usedOp}';
      final pinToken = (res['token'] ?? '').toString();
      _showReceipt(
        isSpectranet && pinToken.isNotEmpty ? 'Spectranet PIN Issued' : 'Data Activated',
        [
          ['Verified Network', usedName],
          ['Plan', '${_selectedPlan!['name']}'],
          [isSmile ? 'Smile Account / Phone' : 'Phone', _dataPhone.text],
          ['Amount', '$_symbol${res['amount']}'],
          if (res['wallet_balance_after'] != null) ['New Balance', '$_symbol${res['wallet_balance_after']}'],
          ['Reference', txId],
        ],
        token: pinToken.isNotEmpty ? pinToken : null,
        tokenLabel: isSpectranet ? 'SPECTRANET PIN / SERIAL' : 'YOUR TOKEN',
      );
    } catch (e) {
      _snack(_errMsg(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  // ---------- Live Electricity Meter Verification (NO hardcoded mock names) ----------
  Future<void> _validateMeter() async {
    final meter = _meterNo.text.replaceAll(RegExp(r'\D'), '');
    if (meter.length < 10 || meter.length > 13) {
      setState(() {
        _meterInfo = null;
        _disco = null;
        _discoName = null;
        _meterError = 'Nigerian meter numbers are 10–13 digits. Please check the number.';
      });
      return;
    }

    setState(() {
      _validating = true;
      _meterInfo = null;
      _meterError = null;
      _disco = null;
      _discoName = null;
    });
    try {
      final res = await _api.validateMeter(
        discoCode: _manualDisco,
        meterNumber: meter,
        meterType: _meterType,
        countryIso: 'NG',
      );
      if (!mounted) return;
      setState(() {
        _disco = (res['disco'] ?? res['biller_code'])?.toString();
        _discoName = (res['disco_name'] ?? res['biller_name'])?.toString();
        _meterInfo = res;
        _meterError = null;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _meterInfo = null;
        _disco = null;
        _discoName = null;
        _meterError = _errMsg(e);
      });
    } finally {
      if (mounted) setState(() => _validating = false);
    }
  }

  void _onMeterChanged(String val) {
    final digits = val.replaceAll(RegExp(r'\D'), '');
    _meterDebounce?.cancel();
    setState(() {
      _disco = null;
      _discoName = null;
      _meterInfo = null;
      _meterError = null;
    });
    if (digits.length >= 10) {
      _meterDebounce = Timer(const Duration(milliseconds: 500), _validateMeter);
    }
  }

  Future<void> _payElectricity() async {
    if (_meterInfo == null) {
      await _validateMeter();
      if (_meterInfo == null) return;
    }
    final amt = double.tryParse(_powerAmount.text) ?? 0;
    if (amt < 500) return _snack('Minimum electricity payment is ₦500.');
    setState(() => _busy = true);
    try {
      final res = await _api.purchaseElectricity(
        discoCode: _disco,
        meterNumber: _meterNo.text.trim(),
        meterType: _meterType,
        amount: amt.toStringAsFixed(2),
        customerName: _meterInfo!['customer_name']?.toString(),
        countryIso: 'NG',
      );
      final txId = '${res['transaction_id']}';
      final usedDisco = '${res['disco'] ?? _disco ?? 'POWER'}';
      final usedDiscoName = '${res['disco_name'] ?? _discoName ?? usedDisco}';
      _showReceipt(
        _meterType == 'PREPAID' ? 'Token Generated' : 'Bill Paid',
        [
          ['Verified Provider', usedDiscoName],
          ['Meter', _meterNo.text],
          ['Customer', '${res['customer_name']}'],
          ['Amount', '$_symbol${res['amount']}'],
          ['Convenience Fee', '$_symbol${res['fee'] ?? '100.00'}'],
          if (res['total_debited'] != null) ['Total Charged', '$_symbol${res['total_debited']}'],
          if (_meterType == 'PREPAID' && (res['units'] ?? '').toString().isNotEmpty) ['Units', '${res['units']}'],
          if (res['wallet_balance_after'] != null) ['New Balance', '$_symbol${res['wallet_balance_after']}'],
          ['Reference', txId],
        ],
        token: _meterType == 'PREPAID' ? '${res['token']}' : null,
      );
    } catch (e) {
      _snack(_errMsg(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  // ---------- International Airtime Actions ----------
  Future<void> _loadIntlCountries() async {
    setState(() => _loadingIntl = true);
    try {
      final list = await _api.getIntlAirtimeCountries();
      if (!mounted) return;
      if (list.isNotEmpty) {
        final gh = list.firstWhere(
          (c) => '${c['code']}'.toUpperCase() == 'GH',
          orElse: () => list.first,
        );
        final picked = Map<String, dynamic>.from(gh as Map);
        setState(() {
          _intlCountries = list;
          _selectedIntlCountry = picked;
        });
        await _onIntlCountrySelected(picked);
      }
    } catch (_) {
    } finally {
      if (mounted) setState(() => _loadingIntl = false);
    }
  }

  Future<void> _onIntlCountrySelected(Map<String, dynamic> country) async {
    final cc = '${country['code']}'.toUpperCase();
    final prefix = '${country['prefix'] ?? ''}';
    setState(() {
      _selectedIntlCountry = country;
      _intlProductTypes = [];
      _intlOperators = [];
      _selectedIntlOperator = null;
      _intlVariations = [];
      _selectedIntlVariation = null;
      _loadingIntl = true;
      if (prefix.isNotEmpty && _intlPhone.text.isEmpty) {
        _intlPhone.text = '+$prefix';
      }
    });
    try {
      final types = await _api.getIntlAirtimeProductTypes(cc);
      if (!mounted) return;
      final ptId = types.isNotEmpty ? '${types.first['product_type_id']}' : '1';
      setState(() {
        _intlProductTypes = types;
        _selectedIntlProductTypeId = ptId;
      });
      await _loadIntlOperators(cc, ptId);
    } catch (_) {
      if (mounted) setState(() => _loadingIntl = false);
    }
  }

  Future<void> _loadIntlOperators(String cc, String ptId) async {
    setState(() {
      _loadingIntl = true;
      _intlOperators = [];
      _selectedIntlOperator = null;
      _intlVariations = [];
      _selectedIntlVariation = null;
    });
    try {
      final ops = await _api.getIntlAirtimeOperators(cc, ptId);
      if (!mounted) return;
      if (ops.isNotEmpty) {
        final firstOp = Map<String, dynamic>.from(ops.first as Map);
        setState(() {
          _intlOperators = ops;
          _selectedIntlOperator = firstOp;
        });
        await _loadIntlVariations('${firstOp['operator_id']}', ptId);
      }
    } catch (_) {
    } finally {
      if (mounted) setState(() => _loadingIntl = false);
    }
  }

  Future<void> _loadIntlVariations(String operatorId, String ptId) async {
    final ccy = '${_selectedIntlCountry?['currency'] ?? 'USD'}';
    setState(() {
      _loadingIntl = true;
      _intlVariations = [];
      _selectedIntlVariation = null;
    });
    try {
      final vars = await _api.getIntlAirtimeVariations(operatorId, ptId, ccy);
      if (!mounted) return;
      setState(() {
        _intlVariations = vars;
        if (vars.isNotEmpty) {
          _selectedIntlVariation = Map<String, dynamic>.from(vars.first as Map);
        }
      });
    } catch (_) {
    } finally {
      if (mounted) setState(() => _loadingIntl = false);
    }
  }

  Future<void> _buyIntlAirtime() async {
    if (_selectedIntlCountry == null || _selectedIntlOperator == null || _selectedIntlVariation == null) {
      return _snack('Select destination country, mobile operator, and top-up package.');
    }
    final digits = _intlPhone.text.replaceAll(RegExp(r'\D'), '');
    if (digits.length < 7) {
      return _snack('Enter a valid international recipient phone number with country code.');
    }
    setState(() => _busy = true);
    try {
      final v = _selectedIntlVariation!;
      final res = await _api.purchaseIntlAirtime(
        countryCode: '${_selectedIntlCountry!['code']}',
        operatorId: '${_selectedIntlOperator!['operator_id']}',
        operatorName: '${_selectedIntlOperator!['name']}',
        productTypeId: _selectedIntlProductTypeId,
        variationCode: '${v['variation_code']}',
        recipientPhone: digits,
        amountNgn: '${v['amount_ngn']}',
        foreignAmount: '${v['foreign_amount'] ?? '10'}',
        countryCurrency: '${_selectedIntlCountry!['currency'] ?? 'USD'}',
      );
      final ccy = '${res['currency'] ?? 'NGN'}';
      final sym = ccy == 'NGN' ? '₦' : '$ccy ';
      _showReceipt(
        'Intl Airtime Sent',
        [
          ['Country', '${_selectedIntlCountry!['name']} (${_selectedIntlCountry!['code']})'],
          ['Operator', '${_selectedIntlOperator!['name']}'],
          ['Package', '${v['name']}'],
          ['Recipient', '+$digits'],
          ['Amount', '$sym${res['amount']}'],
          ['FX Service Fee (1.5%)', '$sym${res['fee']}'],
          ['Total Charged', '$sym${res['total_debited']}'],
          if (res['wallet_balance_after'] != null) ['New Balance', '$sym${res['wallet_balance_after']}'],
          ['Reference', '${res['transaction_id']}'],
        ],
      );
    } catch (e) {
      _snack(_errMsg(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  static const Map<String, List<Map<String, String>>> _clientTvFallback = {
    'dstv': [
      {'variation_code': 'dstv-padi', 'name': 'DStv Padi', 'amount': '4400.00'},
      {'variation_code': 'dstv-yanga', 'name': 'DStv Yanga', 'amount': '6000.00'},
      {'variation_code': 'dstv-confam', 'name': 'DStv Confam', 'amount': '11000.00'},
      {'variation_code': 'dstv79', 'name': 'DStv Compact', 'amount': '19000.00'},
      {'variation_code': 'dstv7', 'name': 'DStv Compact Plus', 'amount': '30000.00'},
      {'variation_code': 'dstv3', 'name': 'DStv Premium', 'amount': '44500.00'},
    ],
    'gotv': [
      {'variation_code': 'gotv-smallie', 'name': 'GOtv Smallie', 'amount': '1900.00'},
      {'variation_code': 'gotv-jinja', 'name': 'GOtv Jinja', 'amount': '3900.00'},
      {'variation_code': 'gotv-jolli', 'name': 'GOtv Jolli', 'amount': '5800.00'},
      {'variation_code': 'gotv-max', 'name': 'GOtv Max', 'amount': '8500.00'},
      {'variation_code': 'gotv-supa', 'name': 'GOtv Supa', 'amount': '11400.00'},
    ],
    'startimes': [
      {'variation_code': 'nova', 'name': 'StarTimes Nova (Monthly)', 'amount': '1900.00'},
      {'variation_code': 'basic', 'name': 'StarTimes Basic (Monthly)', 'amount': '3700.00'},
      {'variation_code': 'smart', 'name': 'StarTimes Smart (Monthly)', 'amount': '4700.00'},
      {'variation_code': 'classic', 'name': 'StarTimes Classic (Monthly)', 'amount': '5500.00'},
      {'variation_code': 'super', 'name': 'StarTimes Super (Monthly)', 'amount': '9000.00'},
    ],
    'showmax': [
      {'variation_code': 'mobile_only', 'name': 'Showmax Mobile Only (Monthly)', 'amount': '1600.00'},
      {'variation_code': 'full', 'name': 'Showmax Entertainment All Devices', 'amount': '3500.00'},
      {'variation_code': 'sports_mobile_only', 'name': 'Showmax Premier League Mobile', 'amount': '3200.00'},
    ],
  };

  static const Map<String, List<Map<String, String>>> _clientEduFallback = {
    'waec': [
      {'variation_code': 'waecdirect', 'name': 'WAEC Result Checker PIN (WASSCE/GCE)', 'amount': '3800.00'},
    ],
    'waec-registration': [
      {'variation_code': 'waec-registraion', 'name': 'WAEC Private Candidate Registration PIN', 'amount': '28500.00'},
    ],
    'jamb': [
      {'variation_code': 'utme-no-mock', 'name': 'JAMB UTME Registration PIN (Without Mock)', 'amount': '6200.00'},
      {'variation_code': 'utme-mock', 'name': 'JAMB UTME Registration PIN (With Mock)', 'amount': '7700.00'},
      {'variation_code': 'de', 'name': 'JAMB Direct Entry (DE) Registration PIN', 'amount': '5700.00'},
    ],
  };

  // ---------- Cable TV Actions ----------
  Future<void> _loadTvBouquets(String serviceId) async {
    setState(() {
      _loadingTvBouquets = true;
      _tvBouquets = [];
      _selectedTvBouquet = null;
    });
    try {
      final list = await _api.getTvBouquets(serviceId);
      if (!mounted) return;
      final resolved = list.isNotEmpty ? list : (_clientTvFallback[serviceId] ?? []);
      setState(() {
        _tvBouquets = resolved;
        if (resolved.isNotEmpty) {
          _selectedTvBouquet = Map<String, dynamic>.from(resolved.first as Map);
        }
      });
    } catch (_) {
      if (!mounted) return;
      final fallback = _clientTvFallback[serviceId] ?? [];
      setState(() {
        _tvBouquets = fallback;
        if (fallback.isNotEmpty) {
          _selectedTvBouquet = Map<String, dynamic>.from(fallback.first);
        }
      });
    } finally {
      if (mounted) setState(() => _loadingTvBouquets = false);
    }
  }

  Future<void> _verifyTvCard() async {
    final digits = _tvSmartcard.text.replaceAll(RegExp(r'\D'), '');
    if (_tvServiceId != 'showmax' && digits.length < 8) {
      setState(() {
        _tvVerifiedInfo = null;
        _tvVerifyError = 'Enter a valid Smartcard / IUC number (at least 8 digits).';
      });
      return;
    }
    setState(() {
      _verifyingTv = true;
      _tvVerifiedInfo = null;
      _tvVerifyError = null;
    });
    try {
      final res = await _api.verifyTvSmartcard(serviceId: _tvServiceId, smartcardNumber: digits);
      if (!mounted) return;
      setState(() {
        _tvVerifiedInfo = res;
        _tvVerifyError = null;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _tvVerifiedInfo = null;
        _tvVerifyError = _errMsg(e);
      });
    } finally {
      if (mounted) setState(() => _verifyingTv = false);
    }
  }

  void _onTvCardChanged(String val) {
    _tvDebounce?.cancel();
    setState(() {
      _tvVerifiedInfo = null;
      _tvVerifyError = null;
    });
    final digits = val.replaceAll(RegExp(r'\D'), '');
    if (_tvServiceId != 'showmax' && digits.length >= 10) {
      _tvDebounce = Timer(const Duration(milliseconds: 500), _verifyTvCard);
    }
  }

  Future<void> _payTvSubscription() async {
    final digits = _tvSmartcard.text.replaceAll(RegExp(r'\D'), '');
    if (digits.length < 8) {
      return _snack(_tvServiceId == 'showmax' ? 'Enter subscriber phone number.' : 'Enter a valid Smartcard / IUC number.');
    }
    if (_selectedTvBouquet == null) return _snack('Select a TV bouquet / plan.');
    if (_tvServiceId != 'showmax' && _tvVerifiedInfo == null) {
      await _verifyTvCard();
      if (_tvVerifiedInfo == null) return;
    }
    setState(() => _busy = true);
    try {
      final b = _selectedTvBouquet!;
      final res = await _api.purchaseTvSubscription(
        serviceId: _tvServiceId,
        smartcardNumber: digits,
        variationCode: '${b['variation_code']}',
        amount: '${b['amount']}',
        customerName: _tvVerifiedInfo?['customer_name']?.toString(),
      );
      _showReceipt(
        'TV Activated',
        [
          ['Provider', '${res['operator_name']}'],
          ['Package', '${b['name']}'],
          [_tvServiceId == 'showmax' ? 'Phone' : 'Smartcard / IUC', digits],
          if (_tvVerifiedInfo?['customer_name'] != null) ['Subscriber', '${_tvVerifiedInfo!['customer_name']}'],
          ['Amount', '$_symbol${res['amount']}'],
          ['Convenience Fee', '$_symbol${res['fee'] ?? '100.00'}'],
          ['Total Charged', '$_symbol${res['total_debited']}'],
          if (res['wallet_balance_after'] != null) ['New Balance', '$_symbol${res['wallet_balance_after']}'],
          ['Reference', '${res['transaction_id']}'],
        ],
        token: (res['token'] ?? '').toString().isNotEmpty ? '${res['token']}' : null,
      );
    } catch (e) {
      _snack(_errMsg(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  // ---------- Education Exam PIN Actions ----------
  Future<void> _loadEduVariations(String serviceId) async {
    setState(() {
      _loadingEduVariations = true;
      _eduVariations = [];
      _selectedEduVariation = null;
    });
    try {
      final list = await _api.getEducationVariations(serviceId);
      if (!mounted) return;
      final resolved = list.isNotEmpty ? list : (_clientEduFallback[serviceId] ?? []);
      setState(() {
        _eduVariations = resolved;
        if (resolved.isNotEmpty) {
          _selectedEduVariation = Map<String, dynamic>.from(resolved.first as Map);
        }
      });
    } catch (_) {
      if (!mounted) return;
      final fallback = _clientEduFallback[serviceId] ?? [];
      setState(() {
        _eduVariations = fallback;
        if (fallback.isNotEmpty) {
          _selectedEduVariation = Map<String, dynamic>.from(fallback.first);
        }
      });
    } finally {
      if (mounted) setState(() => _loadingEduVariations = false);
    }
  }

  Future<void> _verifyJamb() async {
    final pid = _jambProfileCtrl.text.replaceAll(RegExp(r'\D'), '');
    if (pid.length < 8) {
      setState(() {
        _jambVerifiedInfo = null;
        _jambVerifyError = 'Enter a valid 10-digit JAMB Profile ID.';
      });
      return;
    }
    final vcode = '${_selectedEduVariation?['variation_code'] ?? 'utme-no-mock'}';
    setState(() {
      _verifyingJamb = true;
      _jambVerifiedInfo = null;
      _jambVerifyError = null;
    });
    try {
      final res = await _api.verifyJambProfile(profileId: pid, variationCode: vcode);
      if (!mounted) return;
      setState(() {
        _jambVerifiedInfo = res;
        _jambVerifyError = null;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _jambVerifiedInfo = null;
        _jambVerifyError = _errMsg(e);
      });
    } finally {
      if (mounted) setState(() => _verifyingJamb = false);
    }
  }

  Future<void> _payEducationPin() async {
    if (_selectedEduVariation == null) return _snack('Select an exam PIN type.');
    final phoneDigits = _eduPhone.text.replaceAll(RegExp(r'\D'), '');
    if (phoneDigits.length < 10) return _snack('Enter a valid Nigerian phone number to receive the PIN.');
    String? profileId;
    if (_eduServiceId == 'jamb') {
      profileId = _jambProfileCtrl.text.replaceAll(RegExp(r'\D'), '');
      if (profileId.length < 8) return _snack('Enter a valid 10-digit JAMB Profile ID.');
      if (_jambVerifiedInfo == null) {
        await _verifyJamb();
        if (_jambVerifiedInfo == null) return;
      }
    }
    setState(() => _busy = true);
    try {
      final v = _selectedEduVariation!;
      final res = await _api.purchaseEducationPin(
        serviceId: _eduServiceId,
        variationCode: '${v['variation_code']}',
        amount: '${v['amount']}',
        phone: phoneDigits,
        profileId: profileId,
        quantity: _eduQuantity,
      );
      _showReceipt(
        'Exam PIN Issued',
        [
          ['Service', '${res['operator_name']}'],
          ['Exam Type', '${v['name']}'],
          if ((res['candidate_name'] ?? '').toString().isNotEmpty) ['Candidate', '${res['candidate_name']}'],
          if (profileId != null && profileId.isNotEmpty) ['JAMB Profile ID', profileId],
          ['Quantity', '$_eduQuantity'],
          ['Amount', '$_symbol${res['amount']}'],
          ['Convenience Fee', '$_symbol${res['fee'] ?? '100.00'}'],
          ['Total Charged', '$_symbol${res['total_debited']}'],
          if (res['wallet_balance_after'] != null) ['New Balance', '$_symbol${res['wallet_balance_after']}'],
          ['Reference', '${res['transaction_id']}'],
        ],
        token: (res['token'] ?? '').toString().isNotEmpty ? '${res['token']}' : null,
        tokenLabel: 'EXAM PIN / SERIAL',
      );
    } catch (e) {
      _snack(_errMsg(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _showReceipt(
    String title,
    List<List<String>> rows, {
    String? token,
    String tokenLabel = 'YOUR TOKEN',
  }) {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(24))),
      builder: (ctx) => Padding(
        padding: const EdgeInsets.fromLTRB(24, 24, 24, 32),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.check_circle, color: PayNoraColors.success, size: 64),
            const SizedBox(height: 12),
            Text(title, style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w900)),
            const SizedBox(height: 18),
            if (token != null) ...[
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(16),
                decoration: BoxDecoration(
                  color: PayNoraColors.brandPrimary,
                  borderRadius: BorderRadius.circular(14),
                ),
                child: Column(children: [
                  Text(tokenLabel, style: const TextStyle(color: Colors.white70, fontSize: 11, fontWeight: FontWeight.bold)),
                  const SizedBox(height: 6),
                  SelectableText(token,
                      style: const TextStyle(color: Colors.white, fontSize: 20, fontWeight: FontWeight.w900, letterSpacing: 1.5)),
                ]),
              ),
              TextButton.icon(
                onPressed: () {
                  Clipboard.setData(ClipboardData(text: token.replaceAll('-', '')));
                  ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Token copied')));
                },
                icon: const Icon(Icons.copy, size: 18),
                label: const Text('Copy Token'),
              ),
              const SizedBox(height: 8),
            ],
            ...rows.map((r) => Padding(
                  padding: const EdgeInsets.symmetric(vertical: 5),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(r[0], style: const TextStyle(color: Colors.grey)),
                      Flexible(child: Text(r[1], textAlign: TextAlign.right, style: const TextStyle(fontWeight: FontWeight.w700))),
                    ],
                  ),
                )),
            const SizedBox(height: 18),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: () {
                      final ref = rows.firstWhere((r) => r[0] == 'Reference', orElse: () => ['Reference', 'SM_BILL'])[1];
                      final amt = rows.firstWhere((r) => r[0] == 'Amount', orElse: () => ['Amount', ''])[1];
                      ReceiptPdfService.shareReceiptPdf(
                        title: title,
                        amountDisplay: amt,
                        statusLabel: 'SUCCESSFUL',
                        reference: ref,
                        rows: rows,
                        token: token,
                      );
                    },
                    icon: const Icon(Icons.share_rounded, size: 17, color: PayNoraColors.brandSecondary),
                    label: const Text('Send PDF', style: TextStyle(fontWeight: FontWeight.w800, color: PayNoraColors.brandSecondary)),
                    style: OutlinedButton.styleFrom(
                      padding: const EdgeInsets.symmetric(vertical: 12),
                      side: const BorderSide(color: PayNoraColors.brandSecondary),
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                    ),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: () {
                      final ref = rows.firstWhere((r) => r[0] == 'Reference', orElse: () => ['Reference', 'SM_BILL'])[1];
                      final amt = rows.firstWhere((r) => r[0] == 'Amount', orElse: () => ['Amount', ''])[1];
                      ReceiptPdfService.printReceiptPdf(
                        title: title,
                        amountDisplay: amt,
                        statusLabel: 'SUCCESSFUL',
                        reference: ref,
                        rows: rows,
                        token: token,
                      );
                    },
                    icon: const Icon(Icons.print_rounded, size: 17, color: PayNoraColors.brandPrimary),
                    label: const Text('Print Receipt', style: TextStyle(fontWeight: FontWeight.w800, color: PayNoraColors.brandPrimary)),
                    style: OutlinedButton.styleFrom(
                      padding: const EdgeInsets.symmetric(vertical: 12),
                      side: const BorderSide(color: PayNoraColors.brandPrimary),
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            SizedBox(
              width: double.infinity,
              height: 50,
              child: ElevatedButton(
                onPressed: () => Navigator.pop(ctx),
                style: ElevatedButton.styleFrom(backgroundColor: PayNoraColors.brandPrimary),
                child: const Text('Done', style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold)),
              ),
            ),
          ],
        ),
      ),
    );
  }

  // ---------- UI ----------
  @override
  Widget build(BuildContext context) {
    final isDark = ThemeNotifier.instance.isDarkMode;
    final lockedOutsideNigeria = _profileLoaded && _country != 'NG';

    return Scaffold(
      backgroundColor: Theme.of(context).scaffoldBackgroundColor,
      appBar: AppBar(
        title: const Text('Bills, TV, Exam & Top-Up',
            style: TextStyle(fontWeight: FontWeight.w800, fontSize: 17, color: Colors.white)),
        backgroundColor: isDark ? PayNoraColors.darkSurface : PayNoraColors.brandPrimary,
        iconTheme: const IconThemeData(color: Colors.white),
        elevation: 0,
        bottom: TabBar(
          controller: _tabs,
          indicatorColor: PayNoraColors.brandSecondary,
          labelColor: Colors.white,
          unselectedLabelColor: Colors.white60,
          labelPadding: const EdgeInsets.symmetric(horizontal: 6),
          labelStyle: const TextStyle(fontWeight: FontWeight.w800, fontSize: 11),
          tabs: const [
            Tab(icon: Icon(Icons.phone_in_talk, size: 20), text: 'Airtime'),
            Tab(icon: Icon(Icons.wifi, size: 20), text: 'Data'),
            Tab(icon: Icon(Icons.bolt, size: 20), text: 'Power'),
            Tab(icon: Icon(Icons.live_tv, size: 20), text: 'Cable TV'),
            Tab(icon: Icon(Icons.school, size: 20), text: 'Exam'),
          ],
        ),
      ),
      body: TabBarView(
        controller: _tabs,
        children: [
          _airtimeTab(isDark),
          lockedOutsideNigeria ? _nigeriaOnlyCard(isDark) : _dataTab(isDark),
          lockedOutsideNigeria ? _nigeriaOnlyCard(isDark) : _electricityTab(isDark),
          lockedOutsideNigeria ? _nigeriaOnlyCard(isDark) : _tvTab(isDark),
          lockedOutsideNigeria ? _nigeriaOnlyCard(isDark) : _educationTab(isDark),
        ],
      ),
    );
  }

  Widget _nigeriaOnlyCard(bool isDark) => Center(
        child: Padding(
          padding: const EdgeInsets.all(28),
          child: Container(
            padding: const EdgeInsets.all(24),
            decoration: BoxDecoration(
              color: isDark ? PayNoraColors.darkCard : Colors.white,
              borderRadius: BorderRadius.circular(20),
              border: Border.all(color: isDark ? PayNoraColors.darkBorder : PayNoraColors.lightBorder),
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Icon(Icons.lock_outline_rounded, size: 54, color: PayNoraColors.warning),
                const SizedBox(height: 14),
                const Text('Nigeria Only Service', style: TextStyle(fontSize: 19, fontWeight: FontWeight.w900)),
                const SizedBox(height: 8),
                Text(
                  'Nigerian Mobile Data, Electricity, Cable TV, and WAEC/JAMB PINs are available to Nigerian (NG / NGN) accounts.\n\nYour account country is $_country. You can still send International Airtime in the Airtime tab!',
                  textAlign: TextAlign.center,
                  style: const TextStyle(color: Colors.grey, fontSize: 13, height: 1.5),
                ),
              ],
            ),
          ),
        ),
      );

  Widget _card(bool isDark, List<Widget> children) => Container(
        padding: const EdgeInsets.all(18),
        margin: const EdgeInsets.only(bottom: 18),
        decoration: BoxDecoration(
          color: isDark ? PayNoraColors.darkCard : Colors.white,
          borderRadius: BorderRadius.circular(18),
          border: Border.all(color: isDark ? PayNoraColors.darkBorder : PayNoraColors.lightBorder),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: children),
      );

  Widget _label(String t) => Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: Text(t, style: const TextStyle(color: Colors.grey, fontSize: 11, fontWeight: FontWeight.bold)),
      );

  Widget _networkStatusBadge({
    required String? name,
    required String? icon,
    required bool verified,
    required bool? ported,
    required bool detecting,
    required String? message,
    required VoidCallback onChangeNetwork,
  }) {
    if (detecting) {
      return const Padding(
        padding: EdgeInsets.only(top: 10),
        child: Row(
          children: [
            SizedBox(width: 14, height: 14, child: CircularProgressIndicator(strokeWidth: 2)),
            SizedBox(width: 8),
            Text('Checking live network & porting status...', style: TextStyle(fontSize: 12, color: Colors.grey)),
          ],
        ),
      );
    }
    if (name == null) {
      return Padding(
        padding: const EdgeInsets.only(top: 8),
        child: Row(
          children: [
            Expanded(
              child: Text(
                message ?? 'Enter an 11-digit Nigerian phone number to detect its current network.',
                style: const TextStyle(fontSize: 11, color: Colors.grey),
              ),
            ),
            TextButton(
              onPressed: onChangeNetwork,
              child: const Text('Select Network', style: TextStyle(fontSize: 11, fontWeight: FontWeight.bold)),
            ),
          ],
        ),
      );
    }

    final color = verified ? PayNoraColors.success : PayNoraColors.warning;
    final badgeTitle = verified
        ? (ported == true ? 'Live Verified (Ported): $name' : 'Live Verified Network: $name')
        : 'Prefix Detected: $name (Tap Change if ported)';

    return Container(
      margin: const EdgeInsets.only(top: 10),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: BoxDecoration(
        color: color.withOpacity(0.12),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: color.withOpacity(0.4)),
      ),
      child: Row(
        children: [
          Icon(verified ? Icons.verified : Icons.sim_card_alert_outlined, color: color, size: 18),
          const SizedBox(width: 8),
          Text(icon ?? '📶', style: const TextStyle(fontSize: 16)),
          const SizedBox(width: 6),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  badgeTitle,
                  style: TextStyle(fontWeight: FontWeight.w800, color: color, fontSize: 12),
                ),
                if (message != null && message.isNotEmpty)
                  Text(message, style: const TextStyle(fontSize: 10, color: Colors.grey)),
              ],
            ),
          ),
          TextButton(
            onPressed: onChangeNetwork,
            child: const Text('Change', style: TextStyle(fontSize: 11, fontWeight: FontWeight.w800)),
          ),
        ],
      ),
    );
  }

  Widget _payButton(String label, VoidCallback onTap) => SizedBox(
        height: 56,
        width: double.infinity,
        child: ElevatedButton.icon(
          onPressed: _busy ? null : onTap,
          icon: _busy
              ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
              : const Icon(Icons.fingerprint, color: Colors.white),
          label: Text(label, style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w800, fontSize: 16)),
          style: ElevatedButton.styleFrom(
            backgroundColor: PayNoraColors.brandSecondary,
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
          ),
        ),
      );

  Widget _airtimeTab(bool isDark) {
    final quickAmounts = ['50', '100', '200', '500', '1000', '2000'];
    final lockedOutsideNigeria = _profileLoaded && _country != 'NG';

    return ListView(padding: const EdgeInsets.all(20), children: [
      _card(isDark, [
        _label('AIRTIME DESTINATION'),
        SegmentedButton<bool>(
          segments: const [
            ButtonSegment<bool>(value: false, label: Text('Nigeria 🇳🇬'), icon: Icon(Icons.phone_android)),
            ButtonSegment<bool>(value: true, label: Text('International 🌍'), icon: Icon(Icons.public)),
          ],
          selected: {_isIntlAirtime},
          onSelectionChanged: (s) {
            if (lockedOutsideNigeria && !s.first) {
              _snack('Local Nigerian VTU requires a Nigerian (NGN) account. Use International Airtime.');
              return;
            }
            setState(() => _isIntlAirtime = s.first);
            if (s.first && _intlCountries.isEmpty) _loadIntlCountries();
          },
        ),
      ]),
      if (!_isIntlAirtime) ...[
        _card(isDark, [
          _label('NIGERIAN PHONE NUMBER (LIVE NETWORK CHECK)'),
          TextField(
            controller: _airPhone,
            keyboardType: TextInputType.phone,
            onChanged: _onAirPhoneChanged,
            decoration: const InputDecoration(
              hintText: 'Enter 11-digit number (e.g. 0803 123 4567)',
              prefixIcon: Icon(Icons.phone_android),
            ),
          ),
          _networkStatusBadge(
            name: _airOperatorName,
            icon: _airOperatorIcon,
            verified: _airVerified,
            ported: _airPorted,
            detecting: _airDetecting,
            message: _airDetectMsg,
            onChangeNetwork: () => _pickNetworkManually(
              onPicked: (code, name, icon) => setState(() {
                _airOperator = code;
                _airOperatorName = name;
                _airOperatorIcon = icon;
                _airVerified = true;
                _airPorted = false;
                _airDetectMsg = 'Network confirmed manually by you.';
              }),
            ),
          ),
          const SizedBox(height: 18),
          _label('AMOUNT (NGN)'),
          TextField(
            controller: _airAmount,
            keyboardType: TextInputType.number,
            style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w900),
            decoration: InputDecoration(prefixText: '$_symbol ', hintText: '0'),
            onChanged: (_) => setState(() {}),
          ),
          const SizedBox(height: 12),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: quickAmounts
                .map((a) => ActionChip(label: Text('$_symbol$a'), onPressed: () => setState(() => _airAmount.text = a)))
                .toList(),
          ),
        ]),
        _payButton(
          'Buy $_symbol${_airAmount.text.isEmpty ? '0' : _airAmount.text} ${_airOperator ?? ''} Airtime',
          _buyAirtime,
        ),
        const SizedBox(height: 12),
        Center(
          child: TextButton.icon(
            icon: const Text('🟣', style: TextStyle(fontSize: 14)),
            label: const Text(
              'Recharging SmileVoice or Smile 4G Account? Tap here',
              style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700),
            ),
            onPressed: () {
              setState(() {
                _dataOperator = 'SMILE';
                _dataOperatorName = 'Smile 4G LTE (Data & SmileVoice)';
                _dataOperatorIcon = '🟣';
                _dataVerified = true;
                _dataCategory = 'All';
                _dataDetectMsg = 'Enter your 10-digit Smile Account ID or 07020 phone number.';
              });
              _loadPlans('SMILE');
              _tabs.animateTo(1);
            },
          ),
        ),
      ] else ...[
        _card(isDark, [
          _label('DESTINATION COUNTRY (150+ COUNTRIES)'),
          if (_intlCountries.isEmpty && _loadingIntl)
            const LinearProgressIndicator()
          else
            DropdownButtonFormField<String>(
              value: _selectedIntlCountry?['code']?.toString(),
              isExpanded: true,
              decoration: const InputDecoration(border: OutlineInputBorder(), prefixIcon: Icon(Icons.flag_outlined)),
              items: _intlCountries
                  .map((c) => DropdownMenuItem<String>(
                        value: '${c['code']}',
                        child: Text('${c['name']} (+${c['prefix'] ?? ''}) · ${c['currency'] ?? ''}'),
                      ))
                  .toList(),
              onChanged: (code) {
                if (code == null) return;
                final found = _intlCountries.firstWhere((c) => '${c['code']}' == code);
                _intlPhone.text = '+${found['prefix'] ?? ''}';
                _onIntlCountrySelected(Map<String, dynamic>.from(found as Map));
              },
            ),
          if (_intlProductTypes.length > 1) ...[
            const SizedBox(height: 14),
            _label('TOP-UP CATEGORY'),
            Wrap(
              spacing: 8,
              children: _intlProductTypes.map((pt) {
                final ptId = '${pt['product_type_id']}';
                final active = _selectedIntlProductTypeId == ptId;
                return ChoiceChip(
                  label: Text('${pt['name']}'),
                  selected: active,
                  selectedColor: PayNoraColors.brandSecondary,
                  labelStyle: TextStyle(color: active ? Colors.white : null, fontWeight: FontWeight.w700),
                  onSelected: (_) {
                    setState(() => _selectedIntlProductTypeId = ptId);
                    if (_selectedIntlCountry != null) {
                      _loadIntlOperators('${_selectedIntlCountry!['code']}', ptId);
                    }
                  },
                );
              }).toList(),
            ),
          ],
          if (_intlOperators.isNotEmpty) ...[
            const SizedBox(height: 14),
            _label('MOBILE NETWORK OPERATOR'),
            DropdownButtonFormField<String>(
              value: _selectedIntlOperator?['operator_id']?.toString(),
              isExpanded: true,
              decoration: const InputDecoration(border: OutlineInputBorder(), prefixIcon: Icon(Icons.cell_tower)),
              items: _intlOperators
                  .map((op) => DropdownMenuItem<String>(
                        value: '${op['operator_id']}',
                        child: Text('${op['name']}'),
                      ))
                  .toList(),
              onChanged: (opId) {
                if (opId == null) return;
                final op = _intlOperators.firstWhere((o) => '${o['operator_id']}' == opId);
                setState(() => _selectedIntlOperator = Map<String, dynamic>.from(op as Map));
                _loadIntlVariations(opId, _selectedIntlProductTypeId);
              },
            ),
          ],
          const SizedBox(height: 14),
          _label('RECIPIENT INTERNATIONAL PHONE NUMBER'),
          TextField(
            controller: _intlPhone,
            keyboardType: TextInputType.phone,
            decoration: InputDecoration(
              hintText: '+${_selectedIntlCountry?['prefix'] ?? '233'} 24 123 4567',
              prefixIcon: const Icon(Icons.phone_forwarded),
            ),
          ),
        ]),
        if (_loadingIntl)
          const Padding(padding: EdgeInsets.only(bottom: 14), child: LinearProgressIndicator())
        else if (_intlVariations.isNotEmpty)
          _card(isDark, [
            _label('SELECT INTERNATIONAL TOP-UP PACKAGE'),
            ..._intlVariations.take(15).map((v) {
              final active = _selectedIntlVariation?['variation_code'] == v['variation_code'];
              return GestureDetector(
                onTap: () => setState(() => _selectedIntlVariation = Map<String, dynamic>.from(v as Map)),
                child: Container(
                  margin: const EdgeInsets.only(bottom: 8),
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(
                      color: active ? PayNoraColors.brandSecondary : (isDark ? PayNoraColors.darkBorder : PayNoraColors.lightBorder),
                      width: active ? 2 : 1,
                    ),
                  ),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Expanded(child: Text('${v['name']}', style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13))),
                      Column(
                        crossAxisAlignment: CrossAxisAlignment.end,
                        children: [
                          Text('₦${v['total_ngn']}', style: const TextStyle(fontWeight: FontWeight.w900, fontSize: 13)),
                          Text('incl. ₦${v['fee_ngn']} FX fee', style: const TextStyle(fontSize: 10, color: Colors.grey)),
                        ],
                      ),
                    ],
                  ),
                ),
              );
            }),
          ]),
        _payButton(
          _selectedIntlVariation == null
              ? 'Select International Package'
              : 'Send Intl Top-Up (₦${_selectedIntlVariation!['total_ngn']})',
          _buyIntlAirtime,
        ),
      ],
    ]);
  }

  Widget _dataTab(bool isDark) {
    final isSmile = _dataOperator == 'SMILE';
    final isSpectranet = _dataOperator == 'SPECTRANET';

    return ListView(padding: const EdgeInsets.all(20), children: [
      _card(isDark, [
        _label('CHOOSE DATA OR 4G BROADBAND NETWORK'),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: _dataOperators.map((op) {
            final code = op['code']!;
            final active = _dataOperator == code;
            final shortLabel = {
              'MTN': 'MTN',
              'AIRTEL': 'Airtel',
              'GLO': 'Glo + SME',
              '9MOBILE': '9mobile + SME',
              'SMILE': 'Smile 4G',
              'SPECTRANET': 'Spectranet',
            }[code] ?? code;
            return ChoiceChip(
              label: Text('${op['icon'] ?? '📶'} $shortLabel'),
              selected: active,
              selectedColor: PayNoraColors.brandSecondary,
              labelStyle: TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w800,
                color: active ? Colors.white : (isDark ? Colors.white70 : Colors.black87),
              ),
              onSelected: (_) {
                final changed = _dataOperator != code;
                setState(() {
                  _dataOperator = code;
                  _dataOperatorName = op['name'];
                  _dataOperatorIcon = op['icon'];
                  _dataVerified = true;
                  _dataPorted = false;
                  _dataCategory = 'All';
                  _dataDetectMsg = code == 'SMILE'
                      ? 'Enter your 10-digit Smile Account ID or 07020 phone number.'
                      : (code == 'SPECTRANET'
                          ? 'Enter your phone number to receive your Spectranet Renewal PIN.'
                          : 'Selected ${op['name']}.');
                });
                if (changed) _loadPlans(code);
              },
            );
          }).toList(),
        ),
        const SizedBox(height: 16),
        _label(
          isSmile
              ? 'SMILE 10-DIGIT ACCOUNT ID OR 07020 PHONE'
              : (isSpectranet
                  ? 'PHONE NUMBER (RECEIVES SPECTRANET PIN)'
                  : 'NIGERIAN PHONE NUMBER (LIVE NETWORK & PLANS)'),
        ),
        TextField(
          controller: _dataPhone,
          keyboardType: TextInputType.phone,
          onChanged: (val) {
            if (_dataOperator == 'SMILE' || _dataOperator == 'SPECTRANET') {
              setState(() {});
              return;
            }
            _onDataPhoneChanged(val);
          },
          decoration: InputDecoration(
            hintText: isSmile
                ? 'Enter 10-digit Smile Account ID or 07020...'
                : 'Enter 11-digit number (e.g. 0802 123 4567)',
            prefixIcon: Icon(isSmile || isSpectranet ? Icons.router_outlined : Icons.phone_android),
          ),
        ),
        if (!isSmile && !isSpectranet)
          _networkStatusBadge(
            name: _dataOperatorName,
            icon: _dataOperatorIcon,
            verified: _dataVerified,
            ported: _dataPorted,
            detecting: _dataDetecting,
            message: _dataDetectMsg,
            onChangeNetwork: () => _pickNetworkManually(
              onPicked: (code, name, icon) {
                final changed = _dataOperator != code;
                setState(() {
                  _dataOperator = code;
                  _dataOperatorName = name;
                  _dataOperatorIcon = icon;
                  _dataVerified = true;
                  _dataPorted = false;
                  _dataDetectMsg = 'Network confirmed manually by you.';
                });
                if (changed) _loadPlans(code);
              },
            ),
          )
        else if (_dataDetectMsg != null)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text(_dataDetectMsg!, style: const TextStyle(fontSize: 11, color: Colors.grey)),
          ),
      ]),
      if (_dataOperator != null)
        _card(isDark, [
          _label('CHOOSE ${_dataOperator!} DATA BUNDLE'),
          if (_plans.isEmpty)
            const LinearProgressIndicator()
          else ...[
            SizedBox(
              height: 38,
              child: ListView.separated(
                scrollDirection: Axis.horizontal,
                itemCount: _dataCategories.length,
                separatorBuilder: (_, __) => const SizedBox(width: 8),
                itemBuilder: (_, idx) {
                  final cat = _dataCategories[idx];
                  final selected = _dataCategory == cat;
                  return ChoiceChip(
                    label: Text(
                      cat == 'Hot' ? '🔥 Hot' : cat,
                      style: TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.w700,
                        color: selected ? Colors.white : (isDark ? Colors.white70 : Colors.black87),
                      ),
                    ),
                    selected: selected,
                    selectedColor: PayNoraColors.brandSecondary,
                    backgroundColor: isDark ? PayNoraColors.darkCardSubtle : PayNoraColors.lightCardSubtle,
                    onSelected: (_) => setState(() => _dataCategory = cat),
                  );
                },
              ),
            ),
            const SizedBox(height: 14),
            ...(() {
              final filtered = _plans.where((p) {
                if (_dataCategory == 'All') return true;
                if (_dataCategory == 'Hot') return p['is_hot'] == true;
                final pCat = (p['category'] ?? '').toString().toLowerCase();
                return pCat == _dataCategory.toLowerCase();
              }).toList();
              if (filtered.isEmpty) {
                return [
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 16),
                    child: Center(
                      child: Text(
                        'No $_dataCategory plans available for $_dataOperator right now. Tap "All" to view every plan.',
                        textAlign: TextAlign.center,
                        style: const TextStyle(fontSize: 12, color: Colors.grey),
                      ),
                    ),
                  ),
                ];
              }
              return filtered.map((p) {
                final active = _selectedPlan?['id'] == p['id'];
                final catBadge = (p['category'] ?? '').toString();
                return GestureDetector(
                  onTap: () => setState(() => _selectedPlan = Map<String, dynamic>.from(p as Map)),
                  child: Container(
                    margin: const EdgeInsets.only(bottom: 10),
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                      borderRadius: BorderRadius.circular(14),
                      border: Border.all(
                        color: active ? PayNoraColors.brandSecondary : (isDark ? PayNoraColors.darkBorder : PayNoraColors.lightBorder),
                        width: active ? 2 : 1,
                      ),
                    ),
                    child: Row(children: [
                      Expanded(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text('${p['name']}', style: const TextStyle(fontWeight: FontWeight.w700)),
                          const SizedBox(height: 3),
                          Row(
                            children: [
                              if (catBadge.isNotEmpty)
                                Container(
                                  margin: const EdgeInsets.only(right: 6),
                                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                                  decoration: BoxDecoration(
                                    color: PayNoraColors.brandSecondary.withOpacity(0.14),
                                    borderRadius: BorderRadius.circular(6),
                                  ),
                                  child: Text(catBadge,
                                      style: const TextStyle(fontSize: 10, fontWeight: FontWeight.w700, color: PayNoraColors.brandSecondary)),
                                ),
                              if ((p['validity'] ?? '').toString().isNotEmpty)
                                Text('${p['validity']}', style: const TextStyle(color: Colors.grey, fontSize: 12)),
                            ],
                          ),
                        ]),
                      ),
                      Text('$_symbol${p['amount']}', style: const TextStyle(fontWeight: FontWeight.w900)),
                    ]),
                  ),
                );
              }).toList();
            })(),
          ],
        ]),
      _payButton(
        _selectedPlan == null ? 'Enter Phone to Load Data Plans' : 'Buy ${_selectedPlan!['allowance']} for $_symbol${_selectedPlan!['amount']}',
        _buyData,
      ),
    ]);
  }

  Widget _electricityTab(bool isDark) {
    final quickAmounts = ['1000', '2000', '5000', '10000', '20000'];

    return ListView(padding: const EdgeInsets.all(20), children: [
      _card(isDark, [
        _label('METER TYPE'),
        SegmentedButton<String>(
          segments: const [
            ButtonSegment(value: 'PREPAID', label: Text('Prepaid'), icon: Icon(Icons.bolt)),
            ButtonSegment(value: 'POSTPAID', label: Text('Postpaid'), icon: Icon(Icons.receipt_long)),
          ],
          selected: {_meterType},
          onSelectionChanged: (s) {
            setState(() {
              _meterType = s.first;
              _meterInfo = null;
              _disco = null;
              _discoName = null;
              _meterError = null;
            });
            if (_meterNo.text.replaceAll(RegExp(r'\D'), '').length >= 10) {
              _validateMeter();
            }
          },
        ),
        const SizedBox(height: 18),
        _label('NIGERIAN METER NUMBER (LIVE UTILITY VERIFICATION)'),
        TextField(
          controller: _meterNo,
          keyboardType: TextInputType.number,
          onChanged: _onMeterChanged,
          decoration: InputDecoration(
            hintText: 'Enter 10–13 digit meter number',
            prefixIcon: const Icon(Icons.electric_meter_outlined),
            suffixIcon: _validating
                ? const Padding(
                    padding: EdgeInsets.all(12),
                    child: SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
                  )
                : IconButton(
                    icon: const Icon(Icons.verified_outlined, color: PayNoraColors.brandSecondary),
                    onPressed: _validateMeter,
                  ),
          ),
        ),
        if (_discos.isNotEmpty) ...[
          const SizedBox(height: 12),
          DropdownButtonFormField<String?>(
            value: _manualDisco,
            isExpanded: true,
            decoration: const InputDecoration(
              labelText: 'Electricity Company (Auto-detected, or choose)',
              border: OutlineInputBorder(),
            ),
            items: [
              const DropdownMenuItem<String?>(value: null, child: Text('Auto-Detect Live from Meter')),
              ..._discos.map((d) => DropdownMenuItem<String?>(
                    value: '${d['code']}',
                    child: Text('${d['name']}'),
                  )),
            ],
            onChanged: (val) {
              setState(() => _manualDisco = val);
              if (_meterNo.text.replaceAll(RegExp(r'\D'), '').length >= 10) {
                _validateMeter();
              }
            },
          ),
        ],
        if (_validating)
          const Padding(
            padding: EdgeInsets.only(top: 10),
            child: Text(
              'Verifying meter live across Nigerian electricity distribution companies...',
              style: TextStyle(fontSize: 12, color: Colors.grey),
            ),
          ),
        if (_meterError != null) ...[
          const SizedBox(height: 12),
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: Colors.red.withOpacity(0.1),
              borderRadius: BorderRadius.circular(12),
              border: Border.all(color: Colors.red.withOpacity(0.4)),
            ),
            child: Row(
              children: [
                const Icon(Icons.error_outline, color: Colors.red, size: 20),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(_meterError!, style: const TextStyle(color: Colors.red, fontSize: 12, fontWeight: FontWeight.w600)),
                ),
              ],
            ),
          ),
        ],
        if (_meterInfo != null) ...[
          const SizedBox(height: 12),
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: PayNoraColors.success.withOpacity(0.12),
              borderRadius: BorderRadius.circular(12),
              border: Border.all(color: PayNoraColors.success.withOpacity(0.4)),
            ),
            child: Row(children: [
              const Icon(Icons.verified_user, color: PayNoraColors.success),
              const SizedBox(width: 10),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('Company: ${_discoName ?? _disco ?? ''}',
                      style: const TextStyle(fontWeight: FontWeight.w800, color: PayNoraColors.success, fontSize: 13)),
                  const SizedBox(height: 2),
                  Text('Meter Owner: ${_meterInfo!['customer_name']}',
                      style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13)),
                  if ((_meterInfo!['address'] ?? '').toString().isNotEmpty)
                    Text('${_meterInfo!['address']}', style: const TextStyle(fontSize: 12, color: Colors.grey)),
                ]),
              ),
            ]),
          ),
        ],
      ]),
      _card(isDark, [
        _label('AMOUNT (NGN) · +₦100.00 CONVENIENCE FEE'),
        TextField(
          controller: _powerAmount,
          keyboardType: TextInputType.number,
          style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w900),
          decoration: InputDecoration(
            prefixText: '$_symbol ',
            hintText: '0',
            helperText: 'Standard ₦100.00 DisCo convenience fee applies on electricity payments',
          ),
          onChanged: (_) => setState(() {}),
        ),
        const SizedBox(height: 12),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: quickAmounts
              .map((a) => ActionChip(label: Text('$_symbol$a'), onPressed: () => setState(() => _powerAmount.text = a)))
              .toList(),
        ),
      ]),
      _payButton(
        _meterType == 'PREPAID' ? 'Buy Token' : 'Pay Bill',
        _payElectricity,
      ),
    ]);
  }

  Widget _comingSoonTab(bool isDark, IconData icon, String title, String subtitle) {
    return ListView(
      padding: const EdgeInsets.all(24),
      children: [
        const SizedBox(height: 24),
        _card(isDark, [
          Center(
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 20, horizontal: 8),
              child: Column(
                children: [
                  Container(
                    padding: const EdgeInsets.all(16),
                    decoration: BoxDecoration(
                      color: PayNoraColors.brandSecondary.withOpacity(0.12),
                      shape: BoxShape.circle,
                    ),
                    child: Icon(icon, size: 36, color: PayNoraColors.brandSecondary),
                  ),
                  const SizedBox(height: 16),
                  Text(title, textAlign: TextAlign.center, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w900)),
                  const SizedBox(height: 8),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                    decoration: BoxDecoration(
                      color: Colors.amber.withOpacity(0.16),
                      borderRadius: BorderRadius.circular(20),
                    ),
                    child: const Text('COMING SOON', style: TextStyle(color: Colors.amber, fontSize: 11, fontWeight: FontWeight.w800, letterSpacing: 0.6)),
                  ),
                  const SizedBox(height: 12),
                  Text(
                    subtitle,
                    textAlign: TextAlign.center,
                    style: const TextStyle(color: Colors.grey, fontSize: 13, height: 1.4),
                  ),
                ],
              ),
            ),
          ),
        ]),
      ],
    );
  }

  Widget _tvTab(bool isDark) {
    if (true) {
      return _comingSoonTab(
        isDark,
        Icons.live_tv_rounded,
        'Cable TV Subscriptions',
        'DStv, GOtv, StarTimes, and Showmax payments are coming soon and will be enabled as soon as our provider review completes.',
      );
    }
    final currentProv = _tvProviders.firstWhere(
      (p) => '${p['id']}' == _tvServiceId,
      orElse: () => _tvProviders.first,
    );
    final needsCard = currentProv['requires_smartcard'] != false;

    return ListView(padding: const EdgeInsets.all(20), children: [
      _card(isDark, [
        _label('CHOOSE CABLE TV PROVIDER'),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: _tvProviders.map((p) {
            final id = '${p['id']}';
            final active = _tvServiceId == id;
            return ChoiceChip(
              label: Text('${p['icon'] ?? '📺'} ${p['short_name'] ?? p['name']}'),
              selected: active,
              selectedColor: PayNoraColors.brandSecondary,
              labelStyle: TextStyle(
                fontWeight: FontWeight.w800,
                color: active ? Colors.white : (isDark ? Colors.white70 : Colors.black87),
              ),
              onSelected: (_) {
                if (_tvServiceId == id) return;
                setState(() {
                  _tvServiceId = id;
                  _tvVerifiedInfo = null;
                  _tvVerifyError = null;
                });
                _loadTvBouquets(id);
              },
            );
          }).toList(),
        ),
        const SizedBox(height: 16),
        _label('${currentProv['label'] ?? 'SMARTCARD / IUC NUMBER'}'.toUpperCase()),
        TextField(
          controller: _tvSmartcard,
          keyboardType: TextInputType.number,
          onChanged: _onTvCardChanged,
          decoration: InputDecoration(
            hintText: needsCard ? 'Enter Smartcard / IUC number' : 'Enter 11-digit phone number',
            prefixIcon: Icon(needsCard ? Icons.smart_display_outlined : Icons.phone_android),
            suffixIcon: !needsCard
                ? null
                : (_verifyingTv
                    ? const Padding(
                        padding: EdgeInsets.all(12),
                        child: SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
                      )
                    : IconButton(
                        icon: const Icon(Icons.verified_outlined, color: PayNoraColors.brandSecondary),
                        onPressed: _verifyTvCard,
                      )),
          ),
        ),
        if (_tvVerifyError != null) ...[
          const SizedBox(height: 10),
          Text(_tvVerifyError!, style: const TextStyle(color: Colors.red, fontSize: 12, fontWeight: FontWeight.w600)),
        ],
        if (_tvVerifiedInfo != null) ...[
          const SizedBox(height: 12),
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: PayNoraColors.success.withOpacity(0.12),
              borderRadius: BorderRadius.circular(12),
              border: Border.all(color: PayNoraColors.success.withOpacity(0.4)),
            ),
            child: Row(children: [
              const Icon(Icons.verified_user, color: PayNoraColors.success),
              const SizedBox(width: 10),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('Subscriber: ${_tvVerifiedInfo!['customer_name']}',
                      style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13)),
                  if ((_tvVerifiedInfo!['current_bouquet'] ?? '').toString().isNotEmpty)
                    Text('Current Bouquet: ${_tvVerifiedInfo!['current_bouquet']}',
                        style: const TextStyle(fontSize: 12, color: Colors.grey)),
                  if ((_tvVerifiedInfo!['account_status'] ?? '').toString().isNotEmpty)
                    Text('Status: ${_tvVerifiedInfo!['account_status']}',
                        style: const TextStyle(fontSize: 11, color: PayNoraColors.success, fontWeight: FontWeight.w700)),
                ]),
              ),
            ]),
          ),
        ],
      ]),
      _card(isDark, [
        _label('SELECT BOUQUET / PLAN · +₦100.00 CONVENIENCE FEE'),
        if (_loadingTvBouquets)
          const LinearProgressIndicator()
        else
          ..._tvBouquets.map((b) {
            final active = _selectedTvBouquet?['variation_code'] == b['variation_code'];
            return GestureDetector(
              onTap: () => setState(() => _selectedTvBouquet = Map<String, dynamic>.from(b as Map)),
              child: Container(
                margin: const EdgeInsets.only(bottom: 10),
                padding: const EdgeInsets.all(13),
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(13),
                  border: Border.all(
                    color: active ? PayNoraColors.brandSecondary : (isDark ? PayNoraColors.darkBorder : PayNoraColors.lightBorder),
                    width: active ? 2 : 1,
                  ),
                ),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Expanded(child: Text('${b['name']}', style: const TextStyle(fontWeight: FontWeight.w700))),
                    Text('$_symbol${b['amount']}', style: const TextStyle(fontWeight: FontWeight.w900)),
                  ],
                ),
              ),
            );
          }),
      ]),
      _payButton(
        _selectedTvBouquet == null
            ? 'Select TV Bouquet'
            : 'Pay $_symbol${_selectedTvBouquet!['amount']} (+₦100 Fee)',
        _payTvSubscription,
      ),
    ]);
  }

  Widget _educationTab(bool isDark) {
    if (true) {
      return _comingSoonTab(
        isDark,
        Icons.school_rounded,
        'Education PIN Vending',
        'WAEC and JAMB PIN purchases are coming soon and will be enabled as soon as our provider review completes.',
      );
    }
    final isJamb = _eduServiceId == 'jamb';

    return ListView(padding: const EdgeInsets.all(20), children: [
      _card(isDark, [
        _label('EXAMINATION BODY'),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: _eduServices.map((s) {
            final id = '${s['id']}';
            final active = _eduServiceId == id;
            return ChoiceChip(
              label: Text('${s['icon'] ?? '🎓'} ${s['short_name'] ?? s['name']}'),
              selected: active,
              selectedColor: PayNoraColors.brandSecondary,
              labelStyle: TextStyle(
                fontWeight: FontWeight.w800,
                color: active ? Colors.white : (isDark ? Colors.white70 : Colors.black87),
              ),
              onSelected: (_) {
                if (_eduServiceId == id) return;
                setState(() {
                  _eduServiceId = id;
                  _jambVerifiedInfo = null;
                  _jambVerifyError = null;
                });
                _loadEduVariations(id);
              },
            );
          }).toList(),
        ),
        if (isJamb) ...[
          const SizedBox(height: 16),
          _label('10-DIGIT JAMB PROFILE ID (LIVE CANDIDATE CHECK)'),
          TextField(
            controller: _jambProfileCtrl,
            keyboardType: TextInputType.number,
            onChanged: (val) {
              _jambDebounce?.cancel();
              setState(() {
                _jambVerifiedInfo = null;
                _jambVerifyError = null;
              });
              if (val.replaceAll(RegExp(r'\D'), '').length >= 10) {
                _jambDebounce = Timer(const Duration(milliseconds: 500), _verifyJamb);
              }
            },
            decoration: InputDecoration(
              hintText: 'Enter 10-digit JAMB Profile ID',
              prefixIcon: const Icon(Icons.badge_outlined),
              suffixIcon: _verifyingJamb
                  ? const Padding(
                      padding: EdgeInsets.all(12),
                      child: SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
                    )
                  : IconButton(
                      icon: const Icon(Icons.verified_outlined, color: PayNoraColors.brandSecondary),
                      onPressed: _verifyJamb,
                    ),
            ),
          ),
          const SizedBox(height: 8),
          Container(
            padding: const EdgeInsets.all(10),
            decoration: BoxDecoration(
              color: PayNoraColors.brandSecondary.withOpacity(0.1),
              borderRadius: BorderRadius.circular(10),
              border: Border.all(color: PayNoraColors.brandSecondary.withOpacity(0.3)),
            ),
            child: const Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(Icons.info_outline_rounded, size: 16, color: PayNoraColors.brandSecondary),
                SizedBox(width: 8),
                Expanded(
                  child: Text(
                    'No code yet? Text NIN <your 11-digit NIN> to 55019 or 66019 (or dial *55019*1*NIN#) to get your 10-digit JAMB Profile Code first, then pay here to receive your official JAMB registration e-PIN.',
                    style: TextStyle(fontSize: 11, height: 1.35),
                  ),
                ),
              ],
            ),
          ),
          if (_jambVerifyError != null) ...[
            const SizedBox(height: 8),
            Text(_jambVerifyError!, style: const TextStyle(color: Colors.red, fontSize: 12, fontWeight: FontWeight.w600)),
          ],
          if (_jambVerifiedInfo != null) ...[
            const SizedBox(height: 12),
            Container(
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: PayNoraColors.success.withOpacity(0.12),
                borderRadius: BorderRadius.circular(12),
                border: Border.all(color: PayNoraColors.success.withOpacity(0.4)),
              ),
              child: Row(children: [
                const Icon(Icons.verified_user, color: PayNoraColors.success),
                const SizedBox(width: 10),
                Expanded(
                  child: Text('Candidate: ${_jambVerifiedInfo!['customer_name']}',
                      style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13)),
                ),
              ]),
            ),
          ],
        ],
        const SizedBox(height: 16),
        _label('CANDIDATE PHONE NUMBER (RECEIVES PIN)'),
        TextField(
          controller: _eduPhone,
          keyboardType: TextInputType.phone,
          decoration: const InputDecoration(
            hintText: '0803 123 4567',
            prefixIcon: Icon(Icons.phone_android),
          ),
        ),
      ]),
      _card(isDark, [
        _label('SELECT EXAM PIN PACKAGE · +₦100.00 CONVENIENCE FEE'),
        if (_loadingEduVariations)
          const LinearProgressIndicator()
        else
          ..._eduVariations.map((v) {
            final active = _selectedEduVariation?['variation_code'] == v['variation_code'];
            return GestureDetector(
              onTap: () => setState(() => _selectedEduVariation = Map<String, dynamic>.from(v as Map)),
              child: Container(
                margin: const EdgeInsets.only(bottom: 10),
                padding: const EdgeInsets.all(13),
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(13),
                  border: Border.all(
                    color: active ? PayNoraColors.brandSecondary : (isDark ? PayNoraColors.darkBorder : PayNoraColors.lightBorder),
                    width: active ? 2 : 1,
                  ),
                ),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Expanded(child: Text('${v['name']}', style: const TextStyle(fontWeight: FontWeight.w700))),
                    Text('$_symbol${v['amount']}', style: const TextStyle(fontWeight: FontWeight.w900)),
                  ],
                ),
              ),
            );
          }),
        if (!isJamb) ...[
          const SizedBox(height: 8),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Text('Quantity', style: TextStyle(fontWeight: FontWeight.w700)),
              Row(
                children: [
                  IconButton(
                    onPressed: _eduQuantity > 1 ? () => setState(() => _eduQuantity--) : null,
                    icon: const Icon(Icons.remove_circle_outline),
                  ),
                  Text('$_eduQuantity', style: const TextStyle(fontWeight: FontWeight.w900, fontSize: 16)),
                  IconButton(
                    onPressed: _eduQuantity < 5 ? () => setState(() => _eduQuantity++) : null,
                    icon: const Icon(Icons.add_circle_outline),
                  ),
                ],
              ),
            ],
          ),
        ],
      ]),
      _payButton(
        _selectedEduVariation == null
            ? 'Select Exam PIN'
            : 'Buy Exam PIN ($_symbol${((double.tryParse('${_selectedEduVariation!['amount']}') ?? 0) * _eduQuantity).toStringAsFixed(2)} + ₦100)',
        _payEducationPin,
      ),
    ]);
  }
}
