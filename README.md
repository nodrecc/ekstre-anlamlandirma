# Ekstre Anlamlandırma – Banka ekstresini Zirve’ye aktarma

**Türkçe** · [English](README.en.md) · [Ayrıntılı kullanım kılavuzu](docs/kullanim.md)

Excel veya CSV banka ekstresini Zirve’ye aktarmak isteyen mali müşavirler için açık kaynaklı bir Windows uygulamasıdır. Banka hareketlerine hesap kodu önerir ve onaylanan hareketleri bir XLS taslağına aktarır.

Bir havalenin açıklamasında hem müşterinin hem de mükellefin adı yazıyorsa hangi hesap seçilmeli? **Ekstre Anlamlandırma**, mali müşavirlik ofisleri için geliştirilen bir Windows uygulamasıdır. Banka ekstresini okur, hareketin yönünü ve taraflarını mükellefin kendi hesap planıyla karşılaştırır. Öneriyi inceleyip onayladığınızda hesap kodunu satıra yazar. Böylece hangi tutarın nereden geldiğini, hangi hesabı seçtiğinizi ve hangi satırların hâlâ açık olduğunu aynı ekranda görebilirsiniz.

![Demo İşletme ekstresinde müşteri tahsilatı ve satıcı ödemesinin hesap kodları doldurulmuş, ATM hareketinin kodu açık.](docs/images/hareketler.png)

*Örnek ekstre, iki öneri onaylandıktan sonra. Ekran görüntülerinin tamamı depodaki kurmaca verilerle çalışan uygulamadan alınmıştır.*

## Üç hareket üzerinde deneyin

[Örnek ekstre](examples/ornek-ekstre.csv) ve [örnek hesap planı](examples/ornek-hesap-plani.xlsx) birlikte kullanılmak üzere hazırlandı. Uygulamayı açtıktan sonra bu deneme için EVREN anahtarı gerekmez.

1. **Mükellef ekle** ile `Demo İşletme` adında bir kayıt oluşturun. **Hesap planı → Zirve Excel’i yükle** üzerinden örnek hesap planını seçin.
2. **Ekstre yükle** ile örnek CSV’yi açın. Üstte **3 hareket** ve **0 kontrol kaydı** görünür. Tablodaki **Satır** numarası, kaynak dosyadaki satırı gösterir.
3. **Önerileri incele** düğmesine basın. İlk iki hareket için önerinin hangi hesaptan geldiğini kontrol edin. **Uygula** sütununda bu iki satırı işaretleyip **Seçili önerileri uygula** düğmesine basın.

| Örnek hareket | Uygulamada göreceğiniz sonuç |
| --- | --- |
| Kurmaca Dokuma’dan Demo İşletme’ye **1.500 TL giriş** | Gönderen, örnek plandaki müşteriyle eşleşir. Öneri `120.01 · KURMACA DOKUMA A.Ş.` olur. |
| Demo İşletme’den Misal Kırtasiye’ye **350 TL çıkış** | Bu kez muhatap alıcıdır. Uygulama örnek plandaki satıcı hesabını, `320.01` kodunu önerir. |
| ATM’den **200 TL nakit yatırma** | Yerel hesap kodu boş kalır. Açıklama nakit yatırıldığını söyler, paranın kimden geldiğini söylemez. Kaynağını biliyorsanız karşılık hesabı kendiniz seçebilirsiniz. |

![Hesap önerilerini inceleme penceresinde iki önerinin tutarı, hesap kodu, kaynağı ve uygulama seçimleri.](docs/images/oneriler.png)

*“Uygula” seçtiğiniz kodu harekete yazmak içindir. “EVREN” sütunu, uygun bir satır için ayrıca görüş istemenizi sağlar. Örnekteki hesap kodları Demo İşletme’nin planına aittir.*

## Excel banka ekstresi Zirve’ye nasıl aktarılır?

**Ekstreyi yükledim, bütün satırlar kırmızı görünüyor.** Excel dosyasında para birimi yazmıyorsa uygulama hareketleri okuyabilir, ancak para birimini doğrulayamadığı satırları kırmızı işaretler. **Hata kontrolü** sekmesinde para birimi uyarısı görüyorsanız **Sütunları eşleştir → Varsayılan para birimi** alanından hesabın gerçek para birimini seçin (TL hesabı için **TRY**) ve eşleştirmeyi onaylayın. Satırlar yeniden değerlendirilir. Hâlâ kırmızı satır varsa nedenini **Hata kontrolü** sekmesinden görebilirsiniz.

- **Ekstreyi okuyun.** XLS, XLSX veya CSV yükleyin. Bankanızın başlıkları tanınmazsa **Sütunları eşleştir** ekranında tarih, açıklama, tutar ve varsa bakiye alanlarını seçin. **Hata kontrolü** bakiyedeki farkları veya okunamayan alanları gösterir. **Ham satırlar** ile kaynağa dönebilirsiniz.
- **Tekrarlanan işlemler için kural oluşturun.** Örneğin her ay aynı açıklamayla gelen bir banka masrafına hesap kodunu bir kez verip **Kural oluştur** ile açıklamanın ilgili bölümünü seçin. Önizlemede hangi satırların eşleştiğini görürsünüz. Kurallar mükellefe, para birimine ve giriş/çıkış yönüne bağlıdır.
- **Geçmiş kayıtları kullanın.** **Geçmiş fişten öğren** ile Zirve yevmiye Excel’inden veya metin içeren muhasebe fişi PDF’sinden kural adayları çıkarabilirsiniz. Kaydetmeden önce adayları siz incelersiniz. Banka ekstresi girişi için desteklenen dosyalar XLS, XLSX ve CSV’dir.
- **Zirve taslağını hazırlayın.** Seçili sayfadaki tüm hareketler TRY cinsindeyse ve her satıra karşılık hesap kodu verdiyseniz **Zirve XLS taslağı** düğmesiyle Excel 97–2003 dosyası oluşturabilirsiniz. Dosyada tarih, fiş numarası, açıklama, borç, alacak, işlem tutarı ve karşılık hesap kodu bulunur. Zirve’ye aktarırken sütunları eşleştirip fişi kontrol edin.

## EVREN hangi aşamada devreye girer?

Ekstre okuma, tutar ve bakiye kontrolleri, kural eşleştirmesi ve XLS üretimi bilgisayarınızda yapılır. **EVREN**, tereddüt ettiğiniz uygun hareketlerde ikinci görüş almak için kullandığınız isteğe bağlı model servisidir. Örnekteki ATM hareketinde **Önerileri incele → EVREN ile öner** ekranını açarak gönderim öncesi görünümü inceleyebilirsiniz.

![EVREN gönderim önizlemesinde nakit işareti, boş API anahtarı alanı ve yanıt bekleyen ATM hareketi.](docs/images/evren-onizleme.png)

*Ekrandaki “ATM nakit yatırma” açıklamasını siz görürsünüz. Bu akışta modele hareket için geçici sıra numarası, giriş yönü, `nakit` işareti ve izin verilen işlem türleri iletilir. Görsel gönderim öncesini gösterir.*

Hesap adayları bulunan ikinci görüş akışında, uygulama adaya `A1` veya `A2` gibi geçici bir etiket verir. İsteğin türüne bağlı olarak genel hesap türü ya da gönderen/alıcı rolü HTTPS üzerinden iletilir. Dönen etiket bilgisayarda gerçek hesap koduyla eşleştirilir. Sonucu inceleyip kullanılacak koda siz karar verirsiniz.

**Verilerin konumu.** Ham ekstre, özgün açıklamalar, tarihler, tutarlar, bakiyeler, firma adları ve gerçek hesap kodları EVREN istek gövdesine eklenmez. Ekstreler ve eşleştirmeler yerelde `%LOCALAPPDATA%\EkstreAnlamlandirma\ekstre.sqlite3` dosyasında tutulur. Yedek almak için uygulamayı kapatıp bu dosyayı kopyalayın. EVREN’i kullanacaksanız API anahtarınızı gönderim ekranına girebilir veya `EVREN_API_KEY` ortam değişkenini tanımlayabilirsiniz. Anahtar bu veritabanına kaydedilmez.

## Windows’ta kaynaktan çalıştırma

Windows x64 ve Python 3.12 ile kullanabilirsiniz. GitHub’da **Code → Download ZIP** ile kaynak kodunu indirip ayıklayın. `app.py` dosyasının bulunduğu klasörde PowerShell açıp aşağıdaki komutları sırayla çalıştırın.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Windows paketi oluşturmak, sütun eşleştirmelerini ayarlamak veya geçmiş fişlerle çalışmak için [kullanım kılavuzuna](docs/kullanim.md) bakabilirsiniz. Katkı ve hata bildirimlerinde, sorunu yeniden gösteren **kurmaca** bir açıklama ile beklediğiniz ve gördüğünüz sonucu paylaşmanız yeterlidir. [Hata ve öneri bildir](https://github.com/nodrecc/ekstre-anlamlandirma/issues) · [MIT lisansı](LICENSE)
