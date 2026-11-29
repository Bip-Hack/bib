import Foundation
import Speech
@main struct Status {
 static func main() async {
  let auth = SFSpeechRecognizer.authorizationStatus()
  print("authorization=\(auth.rawValue) (0 notDetermined, 1 denied, 2 restricted, 3 authorized)")
  let locales = await SpeechTranscriber.installedLocales
  print("installed SpeechTranscriber locales: \(locales.map(\.identifier).sorted())")
 }
}
