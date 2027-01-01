import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import generar_voz_iphone as voice


class HearTextTests(unittest.TestCase):
    def test_spoken_text_skips_java_and_source_and_reads_a_hidden_cloze_as_blank(self):
        fragment = (
            'We use the <code><span class="cloze">[...]</span></code> annotation.'
            '<pre><code>public class Login {}</code></pre>'
            '<small>Spring Start Here</small>'
        )
        self.assertEqual(voice.spoken_text(fragment), "We use the blank annotation.")

    def test_audio_name_is_stable_for_the_same_sentence(self):
        text = "What is the purpose of the @Component annotation in Spring?"
        digest = hashlib.sha1(text.encode("utf-8")).hexdigest()
        self.assertEqual(voice.audio_name(text), f"sr_jenny_{digest}.mp3")

    def test_hear_texts_reads_only_blocks_that_have_a_hear_button(self):
        html = (
            '<div class="sentence">Question text</div>'
            '<button type="button" class="speak">Hear</button>'
            '<div class="extra">Answer text<pre>code</pre></div>'
            '<button type="button" class="speak">Hear</button>'
            '<div class="extra">No button here</div>'
        )
        self.assertEqual(voice.hear_texts(html), ["Question text", "Answer text"])
