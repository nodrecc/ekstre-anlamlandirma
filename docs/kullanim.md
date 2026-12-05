# Ayrıntılı kullanım

[Proje özeti](../README.md) · [English overview](../README.en.md)

## Windows'ta açma

1. Windows ZIP dosyasına sağ tıklayıp **Tümünü ayıkla** seçeneğini kullanın.
2. Ayıklanan klasördeki **EkstreAnlamlandirma.exe** dosyasını açın. Uygulama çalışmak için yanındaki `_internal` klasörünü kullanır.
3. **Mükellef ekle** ile firma oluşturun. XLS, XLSX veya CSV ekstreyi pencereye bırakın ya da **Ekstre yükle** düğmesini kullanın.

XLSX dosyalarını doğrudan yükleyebilirsiniz. Dosya eski sürümde kaydedilmiş ama sütunları tanınmamışsa aynı dosyayı yeniden seçin. Uygulama mevcut kaydı tekrar kontrol eder. Excel sayfası açıldığı hâlde başlıklar farklıysa **Sütunları eşleştir** ile tarih ve tutar sütunlarını seçin.

Paket Windows x64 içindir. Python ve Excel kurulumu gerekmez. Uygulama ekstreleri, hareketleri, eşleştirmeleri ve kontrol kayıtlarını **%LOCALAPPDATA%\EkstreAnlamlandirma\ekstre.sqlite3** dosyasında saklar. Uygulama kapalıyken bu dosyayı kopyalayarak yedek alabilirsiniz. **Orijinali kaydet** düğmesi yüklenen dosyanın bire bir kopyasını verir.

## Ekstreyi kontrol etme

**Ekstreyi yükledim, bütün satırlar kırmızı görünüyor.** Excel dosyasında para birimi yazmıyorsa uygulama hareketleri okuyabilir, ancak para birimini doğrulayamadığı satırları kırmızı işaretler. **Hata kontrolü** sekmesinde para birimi uyarısı görüyorsanız **Sütunları eşleştir → Varsayılan para birimi** alanından hesabın gerçek para birimini seçin (TL hesabı için **TRY**) ve eşleştirmeyi onaylayın. Satırlar yeniden değerlendirilir. Hâlâ kırmızı satır varsa nedenini **Hata kontrolü** sekmesinden görebilirsiniz.

**Tüm verileri sıfırla** düğmesi onaydan sonra uygulamadaki mükellefleri, ekstreleri, hesap planlarını ve kayıtlı kuralları siler. Bilgisayardaki orijinal Excel dosyaları korunur.

- **Hareketler** tarih, açıklama, giriş, çıkış, bakiye, döviz birimi ve kaynak satırı gösterir. Kontrol gerektiren hareketler kırmızı işaretlenir.
- **Hata kontrolü** eşleşmeyen satırları ve bakiye farklarını gösterir. **Ham satırlar** sekmesinden ilgili satırı açabilirsiniz.
- **Sütunları eşleştir** ile tarih ve tutar sütunlarını, satır aralığını, para birimini ve bakiye kontrolü sırasını düzenleyebilirsiniz. Aynı başlık yapısı için sütun seçimi ilgili mükellefte yeniden kullanılır. Hesap para birimini her ekstrede ayrıca kontrol edin.
- **Karşılık hesap kodu** alanına seçili hareketin kodunu yazabilirsiniz. Excel'de tek bir kod sütununu kopyalayıp ilk hareketi seçtikten sonra **Kod listesini yapıştır** düğmesine basın. Aradaki boş hücreler listedeki satır sırasını korur ve karşılık gelen kodu temizler.
- Tekrar kullanılmasını istediğiniz bir kodu girdikten sonra hareketi seçip **Kural oluştur** düğmesine basın. Açıklamanın tamamını veya belli bir kelime grubunu eşleştirebilirsiniz. Kural seçili mükellef, para birimi ve giriş/çıkış yönüyle sınırlıdır. Kalıbı değiştirirken geçerli ekstre sayfasında eşleşen hareketleri ve kodu boş satır sayısını önizlemede görebilirsiniz.
- **Önerileri incele**, seçili ekstre sayfasındaki kodu boş hareketlerin eşleşmelerini gösterir. Çakışan satırda aday hesaplardan birini seçin ve **Seçili önerileri uygula** düğmesine basın. **Kuralları yönet** bölümünden kayıtlı kuralları görebilir veya silebilirsiniz.
- **Hesap planı** ekranında **Zirve Excel’i yükle** ile seçili mükellefin detay hesaplarını ekleyin. Dosyadan yalnızca hesap kodu ve adı saklanır. Eşleşen kural yoksa **Önerileri incele** ekranı 120, 127, 131, 135, 136, 320, 329, 331, 335 ve 336 alt hesaplarında cari unvanını arar. Ltd. Şti., A.Ş., İth., İhr., San. ve Tic. gibi unvan kısaltmaları tam yazımlarıyla karşılaştırılır. Tek ortak ad veya sadece faaliyet sözcükleri öneri üretmez. Birden fazla hesap aynı unvana uyarsa çakışma elle incelemeye ayrılır. **Tümünü seç / Seçimi kaldır** uygulanabilir önerilerde kullanılabilir.
- Hesap planını topluca kaldırmak için **Hesap planı → Tümünü seç → Seçili hesapları kaldır** yolunu kullanın. Seçimi mükellef bazında yapın.
- **Geçmiş fişten öğren** için ilgili mükellefin ham ekstresini seçin ve para birimini doğrulayın. Zirve Yevmiye Excel'ini (detay hesaplar ve açıklamalar açık) veya Muhasebe Fişi PDF'sini açıp banka hesabını seçin. Aynı dönem kayıtlarında tarih ve tutar da eşleştirilir. Yevmiye güncel ekstreden daha eskiyse banka hesabının para birimini seçin ve çıkan adayları kontrol edin. Kaydedilen kuralları **Önerileri incele** ile kullanın.
- **Yerel yapay zekâya sor** düğmesi çalışmakta olan Ollama ve kurulu bir yerel model gerektirir. Uygulama yalnızca hücre türlerinden oluşan bir satır özeti paylaşır. Önerilen satırı önizlemede kontrol edip **Önerilen satırı uygula** düğmesine basabilirsiniz.
- **Zirve XLS taslağı** seçili sayfayı Excel 97–2003 biçiminde kaydeder. Hareketler TRY olmalı ve tablonun son sütununda her hareket için karşılık hesap kodu bulunmalıdır. Fiş numarası taslakta 1'den başlar. Zirve'de tarih, açıklama ve tutar sütunlarını elle eşleştirerek içe aktarabilirsiniz.

Hareketler yerel kurallarla okunur. İsteğe bağlı başlangıç önerisi aynı bilgisayardaki yerel modelden alınır.

## EVREN önerileri

Hesap planını yükledikten sonra **Önerileri incele → EVREN ile öner** ekranını açın. EVREN panelindeki HTTPS API adresini ve API anahtarını girin. İsterseniz uygulamayı başlatmadan önce `EVREN_BASE_URL` ve `EVREN_API_KEY` ortam değişkenlerini tanımlayın. Anahtar ekstre veritabanına kaydedilmez.

**EVREN ile öner**, kural veya cari unvanla çözülmeyen, çakışması ve satır uyarısı bulunmayan, bilinen bir işlem işareti taşıyan hareketleri gösterir. Her istekte en çok 25 satır için geçici sıra numarası, giriş/çıkış yönü, sabit işlem işaretleri ve bu işaretlere uyan işlem türleri HTTPS ile gönderilir. Ham ekstre, açıklama, tarih, tutar, bakiye, firma adı ve hesap planı bilgisayarda kalır. İşaret bulunmazsa satır elle incelemeye kalır.

EVREN bir işlem türü önerir. Uygulama, o türe uygun hesap kodu seçeneklerini mükellefin hesap planından yerelde çıkarır. Gönderim için bir grup seçin ve **EVREN’e gönder** düğmesine basın. Sonuç geldiğinde istediğiniz hesapları seçin ve **Seçili kodları uygula** düğmesine basın.

Cari transfer ve fatura ödemesi gibi tanınan işlem türlerini **Önerileri incele** ekranının **EVREN** sütununda işaretleyin. **Seçilenleri EVREN’e sor** ile önizlemeyi açın. Uygun hesap adaylarına geçici etiketler verilir. İşlem işaretleri, yön, aday etiketleri ve genel hesap türleri HTTPS ile gönderilir. Modelin seçtiği etiket yerelde hesap koduna çevrilir ve yerel öneriyle karşılaştırılır. Aday bulunamazsa işlem türü görüşü gösterilebilir. Cari transfer incelemesinde aday etiketleri, belirlenebilen gönderici/alıcı rolleri ve hareketin yönü paylaşılır. Girişte tek gönderici, çıkışta tek alıcı adayı varsa EVREN bu hesabı önerebilir. “EVREN · İkinci görüş” ekranında iki öneriyi karşılaştırıp pencereyi kapatın. Karar verdiğiniz kodu ana ekranda satıra yazabilirsiniz. Cari çakışma incelemesinde uygun bir hesap seçildiğinde **Seçili kodları uygula** düğmesiyle kaydedebilirsiniz.

## Windows paketi oluşturma

Windows x64 ve Python 3.12 ile proje klasöründe:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller==6.16.0
.\.venv\Scripts\python.exe -m PyInstaller EkstreAnlamlandirma.spec
```

Uygulamayı `dist\EkstreAnlamlandirma\EkstreAnlamlandirma.exe` üzerinden açın. Paket taşınacaksa bu klasörün tamamını kopyalayın.
