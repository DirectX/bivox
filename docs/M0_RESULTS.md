# BiVox M0 results — 2026-11-29 12:02:55
torch=2.15.0+cu132 cuda=True NVIDIA GeForce RTX 3090 Ti
sample ru_short  ru_short.wav          11.29s
sample ru_long   ru_long.wav           71.25s
sample en_1      en_1.flac              5.86s
sample en_2      en_2.flac              4.82s
sample mixed     mixed_ru_en.wav       17.50s

## GigaAM VAD
ru_short: frames=282 step=40ms voiced_frac=0.92 mean=0.92
en_1: frames=146 step=40ms voiced_frac=0.85 mean=0.85

## Offline ASR — GigaAM-v4 rnnt, CUDA (fp16 encoder)

### ru_short (11.3s) wall=0.13s RTF=0.012
e2e: Ничьих не требуя похвал, Счастлив уж я надежды сладкой, Что дева с трепетом любви Посмотрит, может быть, украдкой На песни грешные мои У лукоморья дуб зелёный
raw: ничьих не требуя похвал счастлив уж я надежды сладкой что дева с трепетом любви посмотрит может быть украдкой на песни грешные мои у лукоморья дуб зеленый

### ru_long (71.2s) wall=0.27s RTF=0.004
e2e: Вечерня отошла давно, Но в кельях тихо и темно Уже и сам игумен строгий Свои молитвы прекратил И кости ветхие склонил Перекрестясь На одр убогий Кругом и сон и тишина Но церкви дверь отворена Трепещет луч лампады И тускло озаряет он И тёмну живопись икон, И позлащённые оклады И раздаётся в тишине То тяжкий вздох, то шёпот важный И мрачно дремлет в вышине Старинный свод Глухой и влажный Стоят за клиросом Чернец и грешник Неподвижны оба И шёпот их как глас из гроба, И грешник бледен, как мертвец монах. Несчастный, полно перестань: Ужасна исповедь злодея Заплачена тобою дань Тому, кто в злобе пламенея Лукаво грешника блюдёт И к вечной гибели ведёт Смирись, опомнись время, время раскаянья покров Я разрешу тебя Грехов сложи Мучительное бремя.
raw: вечерня отошла давно но в кельях тихо и темно уже и сам игумен строгий свои молитвы прекратил и кости ветхие склонил перекрестясь на одр убогий кругом и сон и тишина но церкви дверь отворена трепещет луч лампады и тускло…

### en_1 (5.9s) wall=0.10s RTF=0.016
e2e: Mister Quilter is the Apostle of the Middle Classes, and we are glad to welcome his gospel.
raw: mister quilter is the apostle of the middle classes and we are glad to welcome his gospel
WER(e2e)=0.0%  WER(raw)=0.0%

### en_2 (4.8s) wall=0.09s RTF=0.018
e2e: Nor is Mister Quilter's manner less interesting than his matter.
raw: nor is mister quilter's manner less interesting than his matter
WER(e2e)=0.0%  WER(raw)=0.0%

### mixed (17.5s) wall=0.16s RTF=0.009
e2e: Ничьих не требуя похвал, Счастлив уж я надежды сладкой, Что дева с трепетом любви Посмотрит, может быть, украдкой На песни грешные мои У Лукоморья дуб зелёный Mr. Quilter is the Apostle of the Middle Classes, and we are glad to welcome his gospel.
raw: ничьих не требуя похвал счастлив уж я надежды сладкой что дева с трепетом любви посмотрит может быть украдкой на песни грешные мои у лукоморья дуб зеленый mr quilter is the apostle of the middle classes and we are glad t…

## Streaming sim ctx=320ms packets=320ms — ru_short.wav
chunks=36 mean_compute=23ms p95=27ms compute_frac_of_realtime=0% wall=0.9s first_text_after=1280ms
final e2e: ный

## Streaming sim ctx=160ms packets=160ms — mixed_ru_en.wav
chunks=110 mean_compute=23ms p95=26ms compute_frac_of_realtime=0% wall=2.6s first_text_after=960ms
final e2e: .

## ONNX full-context, CPU threads=8
ru_short: wall=0.23s RTF=0.02 text=Ничьих не требуя похвал, Счастлив уж я надежды сладкой, Что дева с трепетом любви Посмотрит, может быть, украдкой На пес

## Bench control — multilingual_v2 rnnt (D-001)
ru_short RTF=0.015 Ничьих не требуя похвал, Счастлив уж я надеждой сладкой, Что дева с трепетом любви Посмотрит, может быть, украдкой На пе
en_1 RTF=0.021 Mister Quilter is the apostle of the middle classes, and we are glad to welcome his gospel.
