import 'dart:typed_data';
import 'package:pdf/pdf.dart';
import 'package:pdf/widgets.dart' as pw;
import 'package:printing/printing.dart';

/// Generates clean, plain white-paper official SendMoni PDF receipts
/// that users can print directly or share/send to recipients via WhatsApp, Email, etc.
class ReceiptPdfService {
  static Future<Uint8List> buildWhitePaperReceiptPdf({
    required String title,
    required String amountDisplay,
    required String statusLabel,
    required String reference,
    required List<List<String>> rows,
    String? token,
    String? dateText,
  }) async {
    final doc = pw.Document();
    final nowText = (dateText != null && dateText.trim().isNotEmpty)
        ? dateText.trim()
        : DateTime.now().toLocal().toString().split('.').first;

    doc.addPage(
      pw.Page(
        pageFormat: PdfPageFormat.a4,
        margin: const pw.EdgeInsets.all(36),
        build: (pw.Context ctx) {
          return pw.Container(
            color: PdfColors.white,
            child: pw.Column(
              crossAxisAlignment: pw.CrossAxisAlignment.start,
              children: [
                // Header: Brand + Official Receipt badge
                pw.Row(
                  mainAxisAlignment: pw.MainAxisAlignment.spaceBetween,
                  crossAxisAlignment: pw.CrossAxisAlignment.start,
                  children: [
                    pw.Column(
                      crossAxisAlignment: pw.CrossAxisAlignment.start,
                      children: [
                        pw.Text(
                          'SendMoni',
                          style: pw.TextStyle(
                            fontSize: 24,
                            fontWeight: pw.FontWeight.bold,
                            color: PdfColor.fromInt(0xFF0D253F),
                          ),
                        ),
                        pw.SizedBox(height: 2),
                        pw.Text(
                          'AVENTIQ TECHNOLOGIES LIMITED',
                          style: const pw.TextStyle(
                            fontSize: 9,
                            color: PdfColors.grey700,
                          ),
                        ),
                      ],
                    ),
                    pw.Container(
                      padding: const pw.EdgeInsets.symmetric(horizontal: 12, vertical: 5),
                      decoration: pw.BoxDecoration(
                        border: pw.Border.all(color: PdfColor.fromInt(0xFF15803D), width: 1.2),
                        borderRadius: pw.BorderRadius.circular(6),
                      ),
                      child: pw.Text(
                        statusLabel.toUpperCase(),
                        style: pw.TextStyle(
                          fontSize: 10,
                          fontWeight: pw.FontWeight.bold,
                          color: PdfColor.fromInt(0xFF15803D),
                        ),
                      ),
                    ),
                  ],
                ),
                pw.SizedBox(height: 16),
                pw.Divider(color: PdfColors.grey400, thickness: 1),
                pw.SizedBox(height: 16),

                // Title + Amount
                pw.Text(
                  title,
                  style: pw.TextStyle(
                    fontSize: 15,
                    fontWeight: pw.FontWeight.bold,
                    color: PdfColors.black,
                  ),
                ),
                pw.SizedBox(height: 6),
                pw.Text(
                  amountDisplay,
                  style: pw.TextStyle(
                    fontSize: 28,
                    fontWeight: pw.FontWeight.bold,
                    color: PdfColors.black,
                  ),
                ),
                pw.SizedBox(height: 4),
                pw.Text(
                  'Date & Time: $nowText',
                  style: const pw.TextStyle(fontSize: 10, color: PdfColors.grey700),
                ),

                if (token != null && token.trim().isNotEmpty) ...[
                  pw.SizedBox(height: 18),
                  pw.Container(
                    width: double.infinity,
                    padding: const pw.EdgeInsets.all(14),
                    decoration: pw.BoxDecoration(
                      color: PdfColors.white,
                      border: pw.Border.all(color: PdfColors.black, width: 1.2),
                      borderRadius: pw.BorderRadius.circular(8),
                    ),
                    child: pw.Column(
                      crossAxisAlignment: pw.CrossAxisAlignment.center,
                      children: [
                        pw.Text(
                          'PREPAID ELECTRICITY TOKEN',
                          style: pw.TextStyle(
                            fontSize: 9,
                            fontWeight: pw.FontWeight.bold,
                            color: PdfColors.grey700,
                          ),
                        ),
                        pw.SizedBox(height: 6),
                        pw.Text(
                          token,
                          style: pw.TextStyle(
                            fontSize: 18,
                            fontWeight: pw.FontWeight.bold,
                            color: PdfColors.black,
                            letterSpacing: 1.5,
                          ),
                        ),
                      ],
                    ),
                  ),
                ],

                pw.SizedBox(height: 22),

                // Clean white-paper details table
                pw.Table(
                  border: pw.TableBorder.symmetric(
                    inside: const pw.BorderSide(color: PdfColors.grey300, width: 0.6),
                    outside: const pw.BorderSide(color: PdfColors.grey400, width: 0.8),
                  ),
                  columnWidths: {
                    0: const pw.FlexColumnWidth(2),
                    1: const pw.FlexColumnWidth(3),
                  },
                  children: [
                    for (final row in rows)
                      pw.TableRow(
                        children: [
                          pw.Padding(
                            padding: const pw.EdgeInsets.symmetric(horizontal: 10, vertical: 9),
                            child: pw.Text(
                              row[0],
                              style: const pw.TextStyle(fontSize: 11, color: PdfColors.grey800),
                            ),
                          ),
                          pw.Padding(
                            padding: const pw.EdgeInsets.symmetric(horizontal: 10, vertical: 9),
                            child: pw.Text(
                              row[1],
                              textAlign: pw.TextAlign.right,
                              style: pw.TextStyle(
                                fontSize: 11,
                                fontWeight: pw.FontWeight.bold,
                                color: PdfColors.black,
                              ),
                            ),
                          ),
                        ],
                      ),
                  ],
                ),

                pw.Spacer(),
                pw.Divider(color: PdfColors.grey300, thickness: 0.8),
                pw.SizedBox(height: 8),
                pw.Text(
                  'Transaction Reference: $reference',
                  style: const pw.TextStyle(fontSize: 9, color: PdfColors.grey700),
                ),
                pw.SizedBox(height: 3),
                pw.Text(
                  'This is an official electronic receipt generated by SendMoni (AVENTIQ TECHNOLOGIES LIMITED). Payment processing & settlements are powered by licensed gateways Paystack and Flutterwave.',
                  style: const pw.TextStyle(fontSize: 8.5, color: PdfColors.grey600),
                ),
              ],
            ),
          );
        },
      ),
    );

    return doc.save();
  }

  /// Opens the native Android/iOS share sheet with the plain white-paper PDF receipt
  /// so the user can send it directly to the receiver (WhatsApp, Email, Telegram, etc.).
  static Future<void> shareReceiptPdf({
    required String title,
    required String amountDisplay,
    required String statusLabel,
    required String reference,
    required List<List<String>> rows,
    String? token,
    String? dateText,
  }) async {
    final bytes = await buildWhitePaperReceiptPdf(
      title: title,
      amountDisplay: amountDisplay,
      statusLabel: statusLabel,
      reference: reference,
      rows: rows,
      token: token,
      dateText: dateText,
    );
    final safeRef = reference.replaceAll(RegExp(r'[^a-zA-Z0-9_-]'), '_');
    await Printing.sharePdf(bytes: bytes, filename: 'SendMoni_Receipt_$safeRef.pdf');
  }

  /// Opens the native print preview / Save-as-PDF dialog on plain white paper.
  static Future<void> printReceiptPdf({
    required String title,
    required String amountDisplay,
    required String statusLabel,
    required String reference,
    required List<List<String>> rows,
    String? token,
    String? dateText,
  }) async {
    await Printing.layoutPdf(
      name: 'SendMoni_Receipt_$reference.pdf',
      onLayout: (_) => buildWhitePaperReceiptPdf(
        title: title,
        amountDisplay: amountDisplay,
        statusLabel: statusLabel,
        reference: reference,
        rows: rows,
        token: token,
        dateText: dateText,
      ),
    );
  }
}
