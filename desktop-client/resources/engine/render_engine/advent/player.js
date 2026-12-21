(function(global){
'use strict'
const window={}
window.lyrics={"vi": [{"text": "Tiếng chuông", "start": 0.46, "end": 1.296, "_timeUnit": "sec", "words": [{"word": "Tiếng", "start": 0.46, "end": 0.79}, {"word": "chuông", "start": 0.79, "end": 1.296}]}, {"text": "ngân vang,", "start": 2.03, "end": 2.867, "_timeUnit": "sec", "words": [{"word": "ngân", "start": 2.03, "end": 2.42}, {"word": "vang,", "start": 2.42, "end": 2.867}]}, {"text": "xin Chúa chúc lành", "start": 3.55, "end": 4.997, "_timeUnit": "sec", "words": [{"word": "xin", "start": 3.55, "end": 3.955}, {"word": "Chúa", "start": 3.955, "end": 4.27}, {"word": "chúc", "start": 4.27, "end": 4.51}, {"word": "lành", "start": 4.51, "end": 4.997}]}, {"text": "cho mọi người.", "start": 5.75, "end": 6.737, "_timeUnit": "sec", "words": [{"word": "cho", "start": 5.75, "end": 6.155}, {"word": "mọi", "start": 6.155, "end": 6.455}, {"word": "người.", "start": 6.455, "end": 6.737}]}], "km": [{"text": "សំឡេងជួង", "start": 0.46, "end": 1.743, "_timeUnit": "sec", "words": [{"word": "សំឡេងជួង", "start": 0.46, "end": 1.743}]}, {"text": "បន្លឺឡើង", "start": 2.03, "end": 3.092, "_timeUnit": "sec", "words": [{"word": "បន្លឺឡើង", "start": 2.03, "end": 3.092}]}, {"text": "សូមព្រះប្រទានពរ", "start": 3.55, "end": 5.379, "_timeUnit": "sec", "words": [{"word": "សូមព្រះប្រទានពរ", "start": 3.55, "end": 5.379}]}, {"text": "ដល់អ្នករាល់គ្នា។", "start": 5.75, "end": 7.174, "_timeUnit": "sec", "words": [{"word": "ដល់អ្នករាល់គ្នា។", "start": 5.75, "end": 7.174}]}]};window.hits=[[0.2833, -1, 2.443, -1], [0.545, 1, 2.346, -1], [2.2833, -1, 2.125, -1], [2.5633, 1, 2.188, -1]];window.prayers={"vi": [{"text": "Dưới chân Thánh Giá,", "start": 0.6051, "end": 2.3337, "_timeUnit": "sec", "words": [{"word": "Dưới", "start": 0.6051, "end": 1.0261}, {"word": "chân", "start": 1.0261, "end": 1.3945}, {"word": "Thánh", "start": 1.3945, "end": 1.8156}, {"word": "Giá,", "start": 1.8156, "end": 2.3337}]}, {"text": "con đặt xuống", "start": 2.5325, "end": 3.8249, "_timeUnit": "sec", "words": [{"word": "con", "start": 2.5325, "end": 3.0589}, {"word": "đặt", "start": 3.0589, "end": 3.2869}, {"word": "xuống", "start": 3.2869, "end": 3.8249}]}, {"text": "mọi gánh nặng", "start": 4.1992, "end": 5.2495, "_timeUnit": "sec", "words": [{"word": "mọi", "start": 4.1992, "end": 4.6027}, {"word": "gánh", "start": 4.6027, "end": 4.7606}, {"word": "nặng", "start": 4.7606, "end": 5.2495}]}, {"text": "trong lòng.", "start": 5.4483, "end": 6.3372, "_timeUnit": "sec", "words": [{"word": "trong", "start": 5.4483, "end": 6.0448}, {"word": "lòng.", "start": 6.0448, "end": 6.3372}]}], "km": [{"text": "នៅក្រោមឈើឆ្កាង", "start": 0.5889, "end": 2.4911, "_timeUnit": "sec", "words": [{"word": "នៅក្រោមឈើឆ្កាង", "start": 0.5889, "end": 2.4911}]}, {"text": "ខ្ញុំដាក់ចុះ", "start": 2.6823, "end": 3.869, "_timeUnit": "sec", "words": [{"word": "ខ្ញុំដាក់ចុះ", "start": 2.6823, "end": 3.869}]}, {"text": "រាល់បន្ទុក", "start": 4.229, "end": 5.3224, "_timeUnit": "sec", "words": [{"word": "រាល់បន្ទុក", "start": 4.229, "end": 5.3224}]}, {"text": "ក្នុងចិត្តខ្ញុំ។", "start": 5.5136, "end": 6.9613, "_timeUnit": "sec", "words": [{"word": "ក្នុងចិត្តខ្ញុំ។", "start": 5.5136, "end": 6.9613}]}]};
const {lyrics,hits,prayers}=window
const tracks=[{"id": 1, "lang": "vi", "previewSec": 6.3, "vi": [{"text": "Đêm nay,", "start": 0.36, "end": 1.095, "_timeUnit": "sec", "words": [{"word": "Đêm", "start": 0.36, "end": 0.84}, {"word": "nay,", "start": 0.84, "end": 1.095}]}, {"text": "ngôi sao nhỏ", "start": 1.264, "end": 2.369, "_timeUnit": "sec", "words": [{"word": "ngôi", "start": 1.264, "end": 1.624}, {"word": "sao", "start": 1.624, "end": 2.045}, {"word": "nhỏ", "start": 2.045, "end": 2.369}]}, {"text": "dẫn con về", "start": 2.689, "end": 3.828, "_timeUnit": "sec", "words": [{"word": "dẫn", "start": 2.689, "end": 3.079}, {"word": "con", "start": 3.079, "end": 3.394}, {"word": "về", "start": 3.394, "end": 3.828}]}, {"text": "bên Chúa Hài Đồng.", "start": 3.998, "end": 5.294, "_timeUnit": "sec", "words": [{"word": "bên", "start": 3.998, "end": 4.373}, {"word": "Chúa", "start": 4.373, "end": 4.613}, {"word": "Hài", "start": 4.613, "end": 4.883}, {"word": "Đồng.", "start": 4.883, "end": 5.294}]}], "km": [{"start": 0.36, "end": 1.095, "text": "យប់នេះ"}, {"start": 1.264, "end": 2.369, "text": "ផ្កាយតូចមួយ"}, {"start": 2.689, "end": 3.828, "text": "នាំខ្ញុំទៅជិត"}, {"start": 3.998, "end": 5.294, "text": "ព្រះកុមារយេស៊ូ។"}]}, {"id": 2, "lang": "km", "previewSec": 10.4, "km": [{"text": "ឱព្រះអម្ចាស់", "start": 0.36, "end": 1.568, "_timeUnit": "sec", "words": [{"word": "ឱព្រះអម្ចាស់", "start": 0.36, "end": 1.568}]}, {"text": "ពេលរាត្រីមកដល់", "start": 1.878, "end": 3.585, "_timeUnit": "sec", "words": [{"word": "ពេលរាត្រីមកដល់", "start": 1.878, "end": 3.585}]}, {"text": "សូមថែរក្សា", "start": 4.045, "end": 5.539, "_timeUnit": "sec", "words": [{"word": "សូមថែរក្សា", "start": 4.045, "end": 5.539}]}, {"text": "ក្រុមគ្រួសារខ្ញុំ", "start": 5.849, "end": 7.494, "_timeUnit": "sec", "words": [{"word": "ក្រុមគ្រួសារខ្ញុំ", "start": 5.849, "end": 7.494}]}, {"text": "ឱ្យបានសុខសាន្ត។", "start": 7.954, "end": 9.426, "_timeUnit": "sec", "words": [{"word": "ឱ្យបានសុខសាន្ត។", "start": 7.954, "end": 9.426}]}], "vi": [{"start": 0.36, "end": 1.568, "text": "Lạy Chúa,"}, {"start": 1.878, "end": 3.585, "text": "khi đêm xuống,"}, {"start": 4.045, "end": 5.539, "text": "xin gìn giữ"}, {"start": 5.849, "end": 7.494, "text": "gia đình con"}, {"start": 7.954, "end": 9.426, "text": "trong bình an."}]}, {"id": 3, "lang": "vi", "previewSec": 8.0, "vi": [{"text": "Mẹ Maria ơi,", "start": 0.36, "end": 1.755, "_timeUnit": "sec", "words": [{"word": "Mẹ", "start": 0.36, "end": 0.87}, {"word": "Maria", "start": 0.87, "end": 1.29}, {"word": "ơi,", "start": 1.29, "end": 1.755}]}, {"text": "xin nắm tay con,", "start": 2.065, "end": 3.434, "_timeUnit": "sec", "words": [{"word": "xin", "start": 2.065, "end": 2.5}, {"word": "nắm", "start": 2.5, "end": 2.68}, {"word": "tay", "start": 2.68, "end": 2.965}, {"word": "con,", "start": 2.965, "end": 3.434}]}, {"text": "dắt con đi qua", "start": 3.894, "end": 5.237, "_timeUnit": "sec", "words": [{"word": "dắt", "start": 3.894, "end": 4.224}, {"word": "con", "start": 4.224, "end": 4.584}, {"word": "đi", "start": 4.584, "end": 4.779}, {"word": "qua", "start": 4.779, "end": 5.237}]}, {"text": "những ngày giông bão.", "start": 5.547, "end": 6.932, "_timeUnit": "sec", "words": [{"word": "những", "start": 5.547, "end": 5.757}, {"word": "ngày", "start": 5.757, "end": 6.207}, {"word": "giông", "start": 6.207, "end": 6.642}, {"word": "bão.", "start": 6.642, "end": 6.932}]}], "km": [{"start": 0.36, "end": 1.755, "text": "ឱព្រះនាងម៉ារី"}, {"start": 2.065, "end": 3.434, "text": "សូមកាន់ដៃខ្ញុំ"}, {"start": 3.894, "end": 5.237, "text": "នាំខ្ញុំឆ្លងកាត់"}, {"start": 5.547, "end": 6.932, "text": "ថ្ងៃព្យុះភ្លៀង។"}]}, {"id": 4, "lang": "km", "previewSec": 7.9, "km": [{"text": "ក្នុងឆ្នាំថ្មីនេះ", "start": 0.36, "end": 1.988, "_timeUnit": "sec", "words": [{"word": "ក្នុងឆ្នាំថ្មីនេះ", "start": 0.36, "end": 1.988}]}, {"text": "សូមព្រះអង្គ", "start": 2.158, "end": 3.326, "_timeUnit": "sec", "words": [{"word": "សូមព្រះអង្គ", "start": 2.158, "end": 3.326}]}, {"text": "ប្រទានសេចក្ដីសុខ", "start": 3.646, "end": 5.173, "_timeUnit": "sec", "words": [{"word": "ប្រទានសេចក្ដីសុខ", "start": 3.646, "end": 5.173}]}, {"text": "ដល់គ្រប់គ្រួសារ។", "start": 5.343, "end": 6.865, "_timeUnit": "sec", "words": [{"word": "ដល់គ្រប់គ្រួសារ។", "start": 5.343, "end": 6.865}]}], "vi": [{"start": 0.36, "end": 1.988, "text": "Trong năm mới này,"}, {"start": 2.158, "end": 3.326, "text": "xin Chúa"}, {"start": 3.646, "end": 5.173, "text": "ban bình an"}, {"start": 5.343, "end": 6.865, "text": "cho mọi gia đình."}]}, {"id": 5, "lang": "vi", "previewSec": 6.3, "vi": [{"text": "Đừng sợ!", "start": 0.36, "end": 1.175, "_timeUnit": "sec", "words": [{"word": "Đừng", "start": 0.36, "end": 0.78}, {"word": "sợ!", "start": 0.78, "end": 1.175}]}, {"text": "Có Chúa ở bên.", "start": 1.345, "end": 2.727, "_timeUnit": "sec", "words": [{"word": "Có", "start": 1.345, "end": 1.585}, {"word": "Chúa", "start": 1.585, "end": 2.05}, {"word": "ở", "start": 2.05, "end": 2.245}, {"word": "bên.", "start": 2.245, "end": 2.727}]}, {"text": "Con không bao giờ", "start": 3.047, "end": 4.366, "_timeUnit": "sec", "words": [{"word": "Con", "start": 3.047, "end": 3.422}, {"word": "không", "start": 3.422, "end": 3.692}, {"word": "bao", "start": 3.692, "end": 3.947}, {"word": "giờ", "start": 3.947, "end": 4.366}]}, {"text": "một mình.", "start": 4.536, "end": 5.279, "_timeUnit": "sec", "words": [{"word": "một", "start": 4.536, "end": 4.791}, {"word": "mình.", "start": 4.791, "end": 5.279}]}], "km": [{"start": 0.36, "end": 1.175, "text": "កុំភ័យខ្លាច!"}, {"start": 1.345, "end": 2.727, "text": "ព្រះអង្គនៅជិតអ្នក។"}, {"start": 3.047, "end": 4.366, "text": "អ្នកមិនដែលនៅ"}, {"start": 4.536, "end": 5.279, "text": "ម្នាក់ឯងទេ។"}]}, {"id": 6, "lang": "km", "previewSec": 9.7, "km": [{"text": "រីករាយបុណ្យណូអែល!", "start": 0.36, "end": 2.03, "_timeUnit": "sec", "words": [{"word": "រីករាយបុណ្យណូអែល!", "start": 0.36, "end": 2.03}]}, {"text": "ព្រះយេស៊ូ", "start": 2.2, "end": 3.296, "_timeUnit": "sec", "words": [{"word": "ព្រះយេស៊ូ", "start": 2.2, "end": 3.296}]}, {"text": "បានប្រសូតហើយ។", "start": 3.616, "end": 5.117, "_timeUnit": "sec", "words": [{"word": "បានប្រសូតហើយ។", "start": 3.616, "end": 5.117}]}, {"text": "សូមឱ្យមានសន្តិភាព", "start": 5.287, "end": 6.986, "_timeUnit": "sec", "words": [{"word": "សូមឱ្យមានសន្តិភាព", "start": 5.287, "end": 6.986}]}, {"text": "នៅលើផែនដី។", "start": 7.306, "end": 8.679, "_timeUnit": "sec", "words": [{"word": "នៅលើផែនដី។", "start": 7.306, "end": 8.679}]}], "vi": [{"start": 0.36, "end": 2.03, "text": "Mừng Giáng Sinh!"}, {"start": 2.2, "end": 3.296, "text": "Chúa Giêsu"}, {"start": 3.616, "end": 5.117, "text": "đã giáng sinh."}, {"start": 5.287, "end": 6.986, "text": "Bình an"}, {"start": 7.306, "end": 8.679, "text": "dưới thế."}]}, {"id": 7, "lang": "vi", "previewSec": 7.1, "vi": [{"text": "Năm mới đến rồi!", "start": 0.36, "end": 1.632, "_timeUnit": "sec", "words": [{"word": "Năm", "start": 0.36, "end": 0.63}, {"word": "mới", "start": 0.63, "end": 1.095}, {"word": "đến", "start": 1.095, "end": 1.38}, {"word": "rồi!", "start": 1.38, "end": 1.632}]}, {"text": "Con xin gửi lại", "start": 1.802, "end": 3.037, "_timeUnit": "sec", "words": [{"word": "Con", "start": 1.802, "end": 2.162}, {"word": "xin", "start": 2.162, "end": 2.417}, {"word": "gửi", "start": 2.417, "end": 2.627}, {"word": "lại", "start": 2.627, "end": 3.037}]}, {"text": "những lo âu cũ", "start": 3.357, "end": 4.699, "_timeUnit": "sec", "words": [{"word": "những", "start": 3.357, "end": 3.597}, {"word": "lo", "start": 3.597, "end": 3.972}, {"word": "âu", "start": 3.972, "end": 4.242}, {"word": "cũ", "start": 4.242, "end": 4.699}]}, {"text": "trong tay Chúa.", "start": 4.869, "end": 6.067, "_timeUnit": "sec", "words": [{"word": "trong", "start": 4.869, "end": 5.229}, {"word": "tay", "start": 5.229, "end": 5.529}, {"word": "Chúa.", "start": 5.529, "end": 6.067}]}], "km": [{"start": 0.36, "end": 1.632, "text": "ឆ្នាំថ្មីមកដល់ហើយ!"}, {"start": 1.802, "end": 3.037, "text": "ខ្ញុំសូមផ្ញើ"}, {"start": 3.357, "end": 4.699, "text": "ទុក្ខកង្វល់ចាស់ៗ"}, {"start": 4.869, "end": 6.067, "text": "ក្នុងព្រះហស្តព្រះអង្គ។"}]}, {"id": 8, "lang": "km", "previewSec": 11.0, "km": [{"text": "ឱព្រះនាងម៉ារី", "start": 0.36, "end": 1.976, "_timeUnit": "sec", "words": [{"word": "ឱព្រះនាងម៉ារី", "start": 0.36, "end": 1.976}]}, {"text": "សូមអធិស្ឋាន", "start": 2.286, "end": 3.784, "_timeUnit": "sec", "words": [{"word": "សូមអធិស្ឋាន", "start": 2.286, "end": 3.784}]}, {"text": "ឱ្យយើងខ្ញុំ", "start": 4.244, "end": 5.431, "_timeUnit": "sec", "words": [{"word": "ឱ្យយើងខ្ញុំ", "start": 4.244, "end": 5.431}]}, {"text": "នៅថ្ងៃនេះ", "start": 5.741, "end": 6.817, "_timeUnit": "sec", "words": [{"word": "នៅថ្ងៃនេះ", "start": 5.741, "end": 6.817}]}, {"text": "និងជារៀងរហូត។", "start": 7.277, "end": 8.777, "_timeUnit": "sec", "words": [{"word": "និងជារៀងរហូត។", "start": 7.277, "end": 8.777}]}, {"text": "អាម៉ែន។", "start": 9.087, "end": 9.943, "_timeUnit": "sec", "words": [{"word": "អាម៉ែន។", "start": 9.087, "end": 9.943}]}], "vi": [{"start": 0.36, "end": 1.976, "text": "Lạy Mẹ Maria,"}, {"start": 2.286, "end": 3.784, "text": "xin cầu nguyện"}, {"start": 4.244, "end": 5.431, "text": "cho chúng con"}, {"start": 5.741, "end": 6.817, "text": "hôm nay"}, {"start": 7.277, "end": 8.777, "text": "và mãi mãi."}, {"start": 9.087, "end": 9.943, "text": "Amen."}]}, {"id": 9, "lang": "vi", "previewSec": 7.1, "vi": [{"text": "Chuông ngân vang,", "start": 0.36, "end": 1.429, "_timeUnit": "sec", "words": [{"word": "Chuông", "start": 0.36, "end": 0.57}, {"word": "ngân", "start": 0.57, "end": 0.99}, {"word": "vang,", "start": 0.99, "end": 1.429}]}, {"text": "mừng Chúa giáng sinh!", "start": 1.599, "end": 3.069, "_timeUnit": "sec", "words": [{"word": "mừng", "start": 1.599, "end": 1.974}, {"word": "Chúa", "start": 1.974, "end": 2.364}, {"word": "giáng", "start": 2.364, "end": 2.724}, {"word": "sinh!", "start": 2.724, "end": 3.069}]}, {"text": "Bình an dưới thế", "start": 3.389, "end": 4.719, "_timeUnit": "sec", "words": [{"word": "Bình", "start": 3.389, "end": 3.719}, {"word": "an", "start": 3.719, "end": 4.034}, {"word": "dưới", "start": 4.034, "end": 4.259}, {"word": "thế", "start": 4.259, "end": 4.719}]}, {"text": "cho người thiện tâm.", "start": 4.889, "end": 6.118, "_timeUnit": "sec", "words": [{"word": "cho", "start": 4.889, "end": 5.084}, {"word": "người", "start": 5.084, "end": 5.444}, {"word": "thiện", "start": 5.444, "end": 5.744}, {"word": "tâm.", "start": 5.744, "end": 6.118}]}], "km": [{"start": 0.36, "end": 1.429, "text": "កណ្តឹងបន្លឺឡើង"}, {"start": 1.599, "end": 3.069, "text": "អបអរព្រះយេស៊ូប្រសូត!"}, {"start": 3.389, "end": 4.719, "text": "សន្តិភាពលើផែនដី"}, {"start": 4.889, "end": 6.118, "text": "ដល់មនុស្សមានចិត្តល្អ។"}]}, {"id": 10, "lang": "km", "previewSec": 8.6, "km": [{"text": "រាល់ព្រឹក", "start": 0.36, "end": 1.092, "_timeUnit": "sec", "words": [{"word": "រាល់ព្រឹក", "start": 0.36, "end": 1.092}]}, {"text": "ពេលបើកភ្នែក", "start": 1.262, "end": 2.377, "_timeUnit": "sec", "words": [{"word": "ពេលបើកភ្នែក", "start": 1.262, "end": 2.377}]}, {"text": "ខ្ញុំសូមអរព្រះគុណ", "start": 2.697, "end": 4.66, "_timeUnit": "sec", "words": [{"word": "ខ្ញុំសូមអរព្រះគុណ", "start": 2.697, "end": 4.66}]}, {"text": "ព្រះអង្គ", "start": 4.83, "end": 5.571, "_timeUnit": "sec", "words": [{"word": "ព្រះអង្គ", "start": 4.83, "end": 5.571}]}, {"text": "សម្រាប់ជីវិតថ្មី។", "start": 5.891, "end": 7.594, "_timeUnit": "sec", "words": [{"word": "សម្រាប់ជីវិតថ្មី។", "start": 5.891, "end": 7.594}]}], "vi": [{"start": 0.36, "end": 1.092, "text": "Mỗi sớm mai,"}, {"start": 1.262, "end": 2.377, "text": "khi mở mắt,"}, {"start": 2.697, "end": 4.66, "text": "con xin cảm tạ"}, {"start": 4.83, "end": 5.571, "text": "Chúa"}, {"start": 5.891, "end": 7.594, "text": "vì sự sống mới."}]}]

function _safeNfc(v){const s=String(v??'');return /[\u1000-\u109F]/.test(s)?s:s.normalize('NFC')}
window.lyrics.my=[{"text":"ခေါင်းလောင်းသံ","start":0.36,"end":1.92,"_timeUnit":"sec","words":[{"word":"ခေါင်းလောင်း","start":0.36,"end":1.14},{"word":"သံ","start":1.14,"end":1.92}]},{"text":"မြည်ဟီးလျက်၊","start":2,"end":3.45,"_timeUnit":"sec","words":[{"word":"မြည်ဟီး","start":2,"end":2.75},{"word":"လျက်၊","start":2.75,"end":3.45}]},{"text":"ဘုရားသခင် ကောင်းချီးပေးပါစေ","start":3.55,"end":5.62,"_timeUnit":"sec","words":[{"word":"ဘုရားသခင်","start":3.55,"end":4.55},{"word":"ကောင်းချီးပေးပါစေ","start":4.55,"end":5.62}]},{"text":"လူသားအားလုံးအပေါ်။","start":5.72,"end":7.45,"_timeUnit":"sec","words":[{"word":"လူသားအားလုံး","start":5.72,"end":6.6},{"word":"အပေါ်။","start":6.6,"end":7.45}]}];
window.prayers.my=[{"text":"လက်ဝါးကပ်တိုင် ခြေရင်း၌၊","start":0.6,"end":2.35,"_timeUnit":"sec","words":[{"word":"လက်ဝါးကပ်တိုင်","start":0.6,"end":1.55},{"word":"ခြေရင်း၌၊","start":1.55,"end":2.35}]},{"text":"ကျွန်ုပ် ချထားပါ၏","start":2.55,"end":3.85,"_timeUnit":"sec","words":[{"word":"ကျွန်ုပ်","start":2.55,"end":3.15},{"word":"ချထားပါ၏","start":3.15,"end":3.85}]},{"text":"ဝန်ထုပ်ဝန်ပိုး အားလုံးကို","start":4.2,"end":5.3,"_timeUnit":"sec","words":[{"word":"ဝန်ထုပ်ဝန်ပိုး","start":4.2,"end":4.8},{"word":"အားလုံးကို","start":4.8,"end":5.3}]},{"text":"နှလုံးသားထဲမှ အာမင်။","start":5.48,"end":6.85,"_timeUnit":"sec","words":[{"word":"နှလုံးသားထဲမှ","start":5.48,"end":6.2},{"word":"အာမင်။","start":6.2,"end":6.85}]}];
const _MY_TRACK_TEXTS={"1":["ယနေ့ညတွင်၊","ကြယ်ကလေးသည်","ကျွန်ုပ်ကို ပို့ဆောင်၏","သခင်ယေရှု အနီးသို့။"],"2":["အို အရှင်ဘုရား၊","ညဉ့်နက်ချိန် ရောက်သောအခါ","စောင့်ရှောက်တော်မူပါ","ကျွန်ုပ်တို့ မိသားစုကို","ငြိမ်သက်ခြင်း၌ အာမင်။"],"3":["အို မယ်တော်မာရိ၊","ကျွန်ုပ်လက်ကို တွဲကိုင်ပါ၊","ပို့ဆောင်ပေးတော်မူပါ","မုန်တိုင်းထန်သော နေ့ရက်များ။"],"4":["ဤနှစ်သစ်ကာလ၌၊","ထာဝရဘုရားသခင်","ငြိမ်သက်ခြင်း ပေးသနားပါ","မိသားစုတိုင်း အပေါ်သို့။"],"5":["မကြောက်နှင့်!","ဘုရားသခင် အတူရှိ၏။","သင်သည် မည်သည့်အခါမျှ","တစ်ဦးတည်း မဟုတ်ပါ။"],"6":["ဝမ်းမြောက်ဖွယ် ခရစ္စမတ်!","သခင်ယေရှုခရစ်","ဖွားမြင်တော်မူပြီ။","မြေကြီးပေါ်၌ ငြိမ်သက်ခြင်း","ထာဝရ တည်ပါစေ။"],"7":["နှစ်သစ် ရောက်ပြီ!","ကျွန်ုပ် အပ်နှံပါ၏","စိုးရိမ်ပူပန်မှု အားလုံးကို","ဘုရားသခင်၏ လက်တော်၌။"],"8":["အို မယ်တော်မာရိ၊","ဆုတောင်းပေးတော်မူပါ","ကျွန်ုပ်တို့ အားလုံးအတွက်","ယနေ့ ကာလမှစ၍","ထာဝရ ကာလတိုင်အောင်၊","အာမင်။"],"9":["ခေါင်းလောင်းသံ မြည်ဟီး၏၊","ဖွားမြင်တော်မူခြင်း မင်္ဂလာ!","လောက၌ ငြိမ်သက်ခြင်း","နှလုံးဖြူစင်သူတိုင်း အပေါ်။"],"10":["နံနက်တိုင်း၌၊","နိုးထလာသော အခါ၊","ကျေးဇူးတော် ချီးမွမ်းပါ၏","အရှင်ဘုရားသခင်","အသက်တာသစ် အတွက်။"]};
for(const tr of tracks){
  const ref=tr.vi||tr.km||[];
  const myLines=_MY_TRACK_TEXTS[tr.id]||[];
  tr.my=ref.map((seg,idx)=>{
    const txt=myLines[idx]||seg.text;
    const wArr=txt.split(/\s+/).filter(Boolean);
    const dur=Math.max(0.1,seg.end-seg.start);
    const step=dur/Math.max(1,wArr.length);
    return {text:txt,start:seg.start,end:seg.end,_timeUnit:'sec',words:wArr.map((w,wi)=>({word:w,start:+(seg.start+wi*step).toFixed(3),end:+(seg.start+(wi+1)*step).toFixed(3)}))};
  });
}
const MY_FONTS={"Noto Sans Myanmar UI":"fonts/NotoSansMyanmarUI-Bold.ttf","Noto Sans Myanmar UI ExtraBold":"fonts/NotoSansMyanmarUI-ExtraBold.ttf","Pyidaungsu Bold":"fonts/Pyidaungsu-1.7_Bold.ttf","Samsung Myanmar":"fonts/Samsung Myanmar.ttf","Myanmar Text Bold":"fonts/mmrtextb.ttf","Myanmar Sans Pro":"fonts/MyanmarSansPro.ttf","Padauk Bold":"fonts/Padauk-Bold.ttf","Padauk Book Bold":"fonts/PadaukBook-Bold.ttf","Gantgaw":"fonts/Gantgaw-Regular.ttf","Myanmar Square":"fonts/MyanmarSquare.ttf","Noto Sans Myanmar UI Black":"fonts/NotoSansMyanmarUI-Black.ttf","Myanmar Pauklay":"fonts/MyanmarPauklay.ttf","Masterpiece Uni Round":"fonts/MasterpieceUniRound.ttf","Myanmar Sagar":"fonts/MyanmarSagar.ttf","Myanmar Black":"fonts/MyanmarBlack.ttf","YoeYar-One Bold":"fonts/YoeYar-One Bold.ttf","Myanmar Kuttar":"fonts/MyanmarKuttar.ttf","Noto Sans Myanmar UI Condensed Bold":"fonts/NotoSansMyanmarUI-CondensedBold.ttf","Noto Sans Myanmar UI SemiCondensed Bold":"fonts/NotoSansMyanmarUI-SemiCondensedBold.ttf","Noto Sans Myanmar UI Condensed ExtraBold":"fonts/NotoSansMyanmarUI-CondensedExtraBold.ttf","Noto Serif Myanmar Bold":"fonts/NotoSerifMyanmar-Bold.ttf","Noto Serif Myanmar ExtraBold":"fonts/NotoSerifMyanmar-ExtraBold.ttf","Noto Serif Myanmar Black":"fonts/NotoSerifMyanmar-Black.ttf","Myanmar GantGaw":"fonts/MyanmarGantGaw.ttf","Myanmar Nayone":"fonts/MyanmarNayone.ttf","Myanmar Yinmar":"fonts/MyanmarYinmar.ttf","Myanmar Ponenyet":"fonts/MyanmarPonenyet.ttf","Noto Serif Myanmar SemiCondensed Bold":"fonts/NotoSerifMyanmar-SemiCondensedBold.ttf","Myanmar Sabae":"fonts/MyanmarSabae.ttf","UniBurma":"fonts/UniBurma.ttf","UniBurma FreeHand":"fonts/UniBurma_FreeHand.ttf","Myanmar Tagu":"fonts/MyanmarTagu.ttf","Myanmar Khway":"fonts/MyanmarKhway.ttf","Myanmar Phetsot":"fonts/MyanmarPhetsot.ttf","Noto Sans Myanmar UI ExtraCondensed Bold":"fonts/NotoSansMyanmarUI-ExtraCondensedBold.ttf","Noto Serif Myanmar Condensed Bold":"fonts/NotoSerifMyanmar-CondensedBold.ttf","Myanmar Thuriya":"fonts/MyanmarThuriya.ttf","Myanmar Waso":"fonts/MyanmarWaso.ttf","Yaung Chi Myanmar":"fonts/YaungChiMyanmar-Regular.ttf","Yaung Chi Myanmar Bold":"fonts/YaungChiMyanmar-Bold.ttf"};
const VN_TO_MY={"Alfa Slab One":"Myanmar Black","Anton":"Myanmar Black","Asap Condensed":"Noto Sans Myanmar UI Condensed Bold","Barlow Condensed":"Noto Sans Myanmar UI Condensed ExtraBold","Fjalla One":"Noto Sans Myanmar UI Condensed ExtraBold","Francois One":"Noto Sans Myanmar UI Condensed ExtraBold","League Gothic":"Noto Sans Myanmar UI ExtraCondensed Bold","League Spartan":"Noto Sans Myanmar UI ExtraBold","Oswald":"Noto Sans Myanmar UI Condensed ExtraBold","Road Rage":"Myanmar Thuriya","Roboto Condensed":"Noto Sans Myanmar UI SemiCondensed Bold","Rowdies":"Myanmar Thuriya","Bricolage Grotesque":"Padauk Book Bold","Calistoga":"Noto Serif Myanmar ExtraBold","Cormorant Garamond":"Noto Serif Myanmar Bold","Gelasio":"Noto Serif Myanmar Bold","Lora":"Noto Serif Myanmar Bold","Merriweather":"Yaung Chi Myanmar Bold","Noto Serif":"Noto Serif Myanmar Bold","Playfair Display":"Noto Serif Myanmar ExtraBold","Prata":"Yaung Chi Myanmar","Roboto Slab":"Padauk Book Bold","Source Serif 4 Variable":"Noto Serif Myanmar Bold","Tapestry":"Myanmar Nayone","Yeseva One":"Noto Serif Myanmar ExtraBold","Archivo":"Noto Sans Myanmar UI ExtraBold","Arimo":"Noto Sans Myanmar UI","Baloo 2":"Masterpiece Uni Round","Be Vietnam Pro":"Noto Sans Myanmar UI ExtraBold","Fira Sans":"Noto Sans Myanmar UI","Fredoka":"Masterpiece Uni Round","Inter":"Noto Sans Myanmar UI ExtraBold","Josefin Sans":"Gantgaw","Lato":"Myanmar Sans Pro","LiberationSans":"Noto Sans Myanmar UI","Manrope":"Noto Sans Myanmar UI ExtraBold","Montserrat":"Noto Sans Myanmar UI ExtraBold","Noto Sans":"Noto Sans Myanmar UI","Nunito":"Masterpiece Uni Round","Open Sans":"Pyidaungsu Bold","Quicksand":"Padauk Book Bold","Raleway":"Gantgaw","Roboto":"Noto Sans Myanmar UI","SN Pro":"Masterpiece Uni Round","SourceCodeVF":"Myanmar Square","SourceSans3VF":"Noto Sans Myanmar UI","TikTok Sans":"Noto Sans Myanmar UI ExtraBold","Allura":"UniBurma FreeHand","Bad Script":"UniBurma","Carattere":"UniBurma FreeHand","Dancing Script":"UniBurma","Great Vibes":"UniBurma FreeHand","Lobster":"Myanmar Khway","Merienda":"UniBurma","Pacifico":"Myanmar Phetsot","Pinyon Script":"UniBurma FreeHand","Playwrite AT":"UniBurma","Playwrite NZ Basic":"UniBurma","Dance":"UniBurma","Han":"Padauk Book Bold","Moul":"Noto Serif Myanmar ExtraBold","Be":"Noto Sans Myanmar UI ExtraBold","Bat":"Noto Serif Myanmar Bold","Lob":"Myanmar Khway","Koulen":"Myanmar Black"};
const MY_FONT_LOWER=Object.fromEntries(Object.entries(MY_FONTS).map(([k,v])=>[k.toLowerCase(),[k,v]]));
const VN_TO_MY_LOWER=Object.fromEntries(Object.entries(VN_TO_MY).map(([k,v])=>[k.toLowerCase(),v]));

let currentFont,currentAdj={},custom,language,host=global.adventHost,base='/advent/'
const create=host?host.create:(w,h)=>Object.assign(document.createElement('canvas'),{width:w,height:h})
const image=host?host.image:async file=>{let im=new Image();im.src=base+file;await im.decode();return im}
const fontName=lang=>lang==='my'?'Noto Sans Myanmar UI ExtraBold':(lang==='km'?'Battambang-Bold':'BeVietnamPro-Bold')
const VN_FONTS={"Alfa Slab One":"fonts/AlfaSlabOne-Regular.ttf","Allura":"fonts/Allura-Regular.ttf","Anton":"fonts/Anton-Regular.ttf","Archivo":"fonts/Archivo-VariableFont-wght-Regular.ttf","Arimo":"fonts/Arimo-Bold.ttf","Asap Condensed":"fonts/AsapCondensed-Bold.ttf","Bad Script":"fonts/BadScript-Regular.ttf","Baloo 2":"fonts/Baloo2-VariableFont_wght.ttf","Barlow Condensed":"fonts/BarlowCondensed-Bold.ttf","Be Vietnam Pro":"fonts/BeVietnamPro-Bold.ttf","Bricolage Grotesque":"fonts/BricolageGrotesque-VariableFont_opsz,wdth,wght.ttf","Calistoga":"fonts/Calistoga-Regular.ttf","Carattere":"fonts/Carattere-Regular.ttf","Cormorant Garamond":"fonts/CormorantGaramond-VariableFont-wght-Regular.ttf","Dancing Script":"fonts/DancingScript-VariableFont_wght.ttf","Fira Sans":"fonts/FiraSans-Bold.ttf","Fjalla One":"fonts/FjallaOne-Regular.ttf","Francois One":"fonts/FrancoisOne-Regular.ttf","Fredoka":"fonts/Fredoka-Bold.ttf","Gelasio":"fonts/Gelasio-VariableFont_wght.ttf","Great Vibes":"fonts/GreatVibes-Regular.ttf","Inter":"fonts/Inter-VariableFont-wght-Regular.ttf","Josefin Sans":"fonts/JosefinSans-VariableFont-wght-Regular.ttf","Lato":"fonts/Lato-Bold.ttf","League Gothic":"fonts/LeagueGothic-Regular-VariableFont_wdth.ttf","League Spartan":"fonts/LeagueSpartan-VariableFont-wght-Regular.ttf","LiberationSans":"fonts/LiberationSans-Bold.ttf","Lobster":"fonts/Lobster-Regular.ttf","Lora":"fonts/Lora-Bold.ttf","Manrope":"fonts/Manrope-VariableFont-wght-Regular.ttf","Merienda":"fonts/Merienda-VariableFont_wght.ttf","Merriweather":"fonts/Merriweather-VariableFont-wght-Regular.ttf","Montserrat":"fonts/Montserrat-Bold.ttf","Noto Sans":"fonts/NotoSans-VariableFont-wght-Regular.ttf","Noto Serif":"fonts/NotoSerif-VariableFont_wdth,wght.ttf","Nunito":"fonts/Nunito-VariableFont-wght-Regular.ttf","Open Sans":"fonts/OpenSans-Bold.ttf","Oswald":"fonts/Oswald-Bold.ttf","Pacifico":"fonts/Pacifico-Regular.ttf","Pinyon Script":"fonts/PinyonScript-Regular.ttf","Playfair Display":"fonts/PlayfairDisplay-VariableFont_wght.ttf","Playwrite AT":"fonts/PlaywriteAT-VariableFont_wght.ttf","Playwrite NZ Basic":"fonts/PlaywriteNZBasic-VariableFont_wght.ttf","Prata":"fonts/Prata-Regular.ttf","Quicksand":"fonts/Quicksand-VariableFont_wght-Regular.ttf","Raleway":"fonts/Raleway-VariableFont-wght-Regular.ttf","Road Rage":"fonts/RoadRage-Regular.ttf","Roboto":"fonts/Roboto-Bold.ttf","Roboto Condensed":"fonts/RobotoCondensed-VariableFont_wght.ttf","Roboto Slab":"fonts/RobotoSlab-VariableFont_wght.ttf","Rowdies":"fonts/Rowdies-Bold.ttf","SN Pro":"fonts/SNPro-VariableFont_wght.ttf","Source Serif 4 Variable":"fonts/SourceSerif4Variable-VariableFont-wght-Regular.ttf","SourceCodeVF":"fonts/SourceCodeVF-VariableFont-wght-Regular.ttf","SourceSans3VF":"fonts/SourceSans3VF-VariableFont-wght-Regular.ttf","Tapestry":"fonts/Tapestry-Regular.ttf","TikTok Sans":"fonts/TikTokSans-VariableFont_wght-Regular.ttf","Yeseva One":"fonts/YesevaOne-Regular.ttf"}
const KM_FONTS={"Moul":"fonts-km/Moul-Regular.ttf","Moulpali":"fonts-km/Moulpali-Regular.ttf","Metal":"fonts-km/Metal-Regular.ttf","Odor Mean Chey":"fonts-km/OdorMeanChey-Regular.ttf","Preahvihear":"fonts-km/Preahvihear-Regular.ttf","Koulen":"fonts-km/Koulen-Regular.ttf","Bayon":"fonts-km/Bayon-Regular.ttf","Dangrek":"fonts-km/Dangrek-Regular.ttf","Kdam Thmor Pro":"fonts-km/KdamThmorPro-Regular.ttf","Konkhmer Sleokchher":"fonts-km/KonkhmerSleokchher-Regular.ttf","Bokor":"fonts-km/Bokor-Regular.ttf","Kantumruy Pro":"fonts-km/KantumruyPro_wght.ttf","Noto Sans Khmer":"fonts-km/NotoSansKhmer_wdth_wght.ttf","Koh Santepheap":"fonts-km/KohSantepheap-Bold.ttf","Nokora":"fonts-km/Nokora_wght.ttf","Siemreap":"fonts-km/Siemreap.ttf","Chenla":"fonts-km/Chenla.ttf","Noto Serif Khmer":"fonts-km/NotoSerifKhmer_wdth_wght.ttf","Battambang":"fonts-km/Battambang-Bold.ttf","Suwannaphum":"fonts-km/Suwannaphum-Bold.ttf","Hanuman":"fonts-km/Hanuman_wght.ttf","Content":"fonts-km/Content-Bold.ttf","Khmer":"fonts-km/Khmer.ttf","Taprom":"fonts-km/Taprom-Regular.ttf","Freehand":"fonts-km/Freehand-Regular.ttf","Fasthand":"fonts-km/Fasthand-Regular.ttf","Angkor":"fonts-km/Angkor-Regular.ttf"}
const VN_TO_KM={"Alfa Slab One":"Konkhmer Sleokchher","Anton":"Koulen","Asap Condensed":"Bayon","Barlow Condensed":"Bayon","Fjalla One":"Dangrek","Francois One":"Koulen","League Gothic":"Bokor","League Spartan":"Kdam Thmor Pro","Oswald":"Dangrek","Road Rage":"Angkor","Roboto Condensed":"Bayon","Rowdies":"Konkhmer Sleokchher","Bricolage Grotesque":"Kdam Thmor Pro","Calistoga":"Angkor","Cormorant Garamond":"Metal","Gelasio":"Suwannaphum","Lora":"Battambang","Merriweather":"Noto Serif Khmer","Noto Serif":"Noto Serif Khmer","Playfair Display":"Moul","Prata":"Moulpali","Roboto Slab":"Hanuman","Source Serif 4 Variable":"Noto Serif Khmer","Tapestry":"Odor Mean Chey","Yeseva One":"Preahvihear","Archivo":"Kantumruy Pro","Arimo":"Noto Sans Khmer","Baloo 2":"Koh Santepheap","Be Vietnam Pro":"Kantumruy Pro","Fira Sans":"Nokora","Fredoka":"Koh Santepheap","Inter":"Kantumruy Pro","Josefin Sans":"Chenla","Lato":"Siemreap","LiberationSans":"Noto Sans Khmer","Manrope":"Kantumruy Pro","Montserrat":"Nokora","Noto Sans":"Noto Sans Khmer","Nunito":"Koh Santepheap","Open Sans":"Siemreap","Quicksand":"Chenla","Raleway":"Chenla","Roboto":"Noto Sans Khmer","SN Pro":"Kantumruy Pro","SourceCodeVF":"Kdam Thmor Pro","SourceSans3VF":"Content","TikTok Sans":"Nokora","Allura":"Fasthand","Bad Script":"Freehand","Carattere":"Taprom","Dancing Script":"Taprom","Great Vibes":"Fasthand","Lobster":"Angkor","Merienda":"Freehand","Pacifico":"Taprom","Pinyon Script":"Fasthand","Playwrite AT":"Freehand","Playwrite NZ Basic":"Freehand"}
const VN_FONT_LOWER=Object.fromEntries(Object.entries(VN_FONTS).map(([k,v])=>[k.toLowerCase(),[k,v]]))
const KM_FONT_LOWER=Object.fromEntries(Object.entries(KM_FONTS).map(([k,v])=>[k.toLowerCase(),[k,v]]))
const VN_TO_KM_LOWER=Object.fromEntries(Object.entries(VN_TO_KM).map(([k,v])=>[k.toLowerCase(),v]))
function normHex(v){const m=String(v||'').trim().match(/^#?([0-9a-fA-F]{6})$/);return m?'#'+m[1].toUpperCase():null}
function hexRgba(hex,alpha){const h=String(hex||'#181818').replace('#','');const r=parseInt(h.slice(0,2),16)||0,g=parseInt(h.slice(2,4),16)||0,b=parseInt(h.slice(4,6),16)||0;return 'rgba('+r+','+g+','+b+','+Math.max(0,Math.min(1,alpha)).toFixed(3)+')'}
function optBool(v){if(typeof v==='boolean')return v;if(v===1||v==='1'||v==='true')return true;if(v===0||v==='0'||v==='false')return false;return null}
function resolveFontSpec(reqFont,lang){
 let raw=String(reqFont||'').trim(),def=fontName(lang)
 if(!raw)return lang==='my'?{family:def,relPath:MY_FONTS[def]||'fonts/NotoSansMyanmarUI-ExtraBold.ttf',isDefault:false}:{family:def,relPath:null,isDefault:true}
 if(lang==='my'){
  let low0=raw.toLowerCase()
  if(MY_FONT_LOWER[low0]){const [fam,rel]=MY_FONT_LOWER[low0];return {family:fam,relPath:rel,isDefault:false}}
  const mappedMy=VN_TO_MY[raw]||VN_TO_MY_LOWER[low0]||def
  if(MY_FONTS[mappedMy])return {family:mappedMy,relPath:MY_FONTS[mappedMy],isDefault:false}
 }
 let low=raw.toLowerCase()
 if(low==='bevietnampro-bold')return lang==='km'?{family:'Kantumruy Pro',relPath:KM_FONTS['Kantumruy Pro'],isDefault:false}:{family:'BeVietnamPro-Bold',relPath:null,isDefault:true}
 if(low==='battambang-bold')return {family:'Battambang-Bold',relPath:null,isDefault:lang==='km',altRel:KM_FONTS['Battambang']}
 if(lang==='km'){
  if(KM_FONT_LOWER[low]){const [fam,rel]=KM_FONT_LOWER[low];return {family:fam,relPath:rel,isDefault:false}}
  const mapped=VN_TO_KM[raw]||VN_TO_KM_LOWER[low]
  if(mapped&&KM_FONTS[mapped])return {family:mapped,relPath:KM_FONTS[mapped],isDefault:false}
 }
 if(VN_FONT_LOWER[low]){const [fam,rel]=VN_FONT_LOWER[low];return {family:fam,relPath:rel,isDefault:false}}
 if(KM_FONT_LOWER[low]){const [fam,rel]=KM_FONT_LOWER[low];return {family:fam,relPath:rel,isDefault:false}}
 return {family:raw,relPath:null,isDefault:false,lookupApi:true}
}
function parseAdj(adj,lang){
 const a=adj&&typeof adj==='object'?adj:{}
 const fontSpec=resolveFontSpec(a.font,lang)
 const boldOpt=optBool(a.bold),italicOpt=optBool(a.italic)
 const tc=normHex(a.tc),hc=normHex(a.hc),sc=normHex(a.sc)
 const sw=a.sw!==undefined&&a.sw!==null&&a.sw!==''&&Number.isFinite(Number(a.sw))?Math.max(0,Math.min(24,Number(a.sw))):null
 const strokeOpt=optBool(a.stroke_on)
 const strokeOn=strokeOpt!==null?strokeOpt:((sw!==null||sc!==null)?true:null)
 const bc=normHex(a.bc)
 const bo=a.bo!==undefined&&a.bo!==null&&a.bo!==''&&Number.isFinite(Number(a.bo))?Math.max(0,Math.min(100,Number(a.bo))):null
 const br=a.br!==undefined&&a.br!==null&&a.br!==''&&Number.isFinite(Number(a.br))?Math.max(0,Math.min(36,Number(a.br))):null
 const boxOpt=optBool(a.box)
 const boxOn=boxOpt!==null?boxOpt:((bc!==null||bo!==null)?true:null)
 const lh=a.lh!==undefined&&a.lh!==null&&a.lh!==''&&Number.isFinite(Number(a.lh))?Math.max(0.45,Math.min(2.8,Number(a.lh))):1
 const ls=(lang==='km'||lang==='my')?0:(a.ls!==undefined&&a.ls!==null&&a.ls!==''&&Number.isFinite(Number(a.ls))?Math.max(-6,Math.min(30,Number(a.ls))):0)
 const wrapScale=a.wrap_w!==undefined&&a.wrap_w!==null&&a.wrap_w!==''&&Number.isFinite(Number(a.wrap_w))?Math.max(0.4,Math.min(1.2,Number(a.wrap_w)/85)):1
 const dx=a.dx!==undefined&&a.dx!==null&&a.dx!==''&&Number.isFinite(Number(a.dx))?Number(a.dx):(a.pos_x!==undefined&&a.pos_x!==null&&a.pos_x!==''&&Number.isFinite(Number(a.pos_x))?(Number(a.pos_x)-0.5)*100:0)
 const dy=a.dy!==undefined&&a.dy!==null&&a.dy!==''&&Number.isFinite(Number(a.dy))?Number(a.dy):(a.pos_y!==undefined&&a.pos_y!==null&&a.pos_y!==''&&Number.isFinite(Number(a.pos_y))?(Number(a.pos_y)-0.533)*100:0)
 const scale=a.scale!==undefined&&a.scale!==null&&a.scale!==''&&Number.isFinite(Number(a.scale))&&Number(a.scale)>0?Math.max(0.3,Math.min(2.0,Number(a.scale))):1
 const text=typeof a.text==='string'&&a.text.trim()?a.text.trim():''
 const singleOpt=optBool(a.single_line)===true
 return {fontSpec,font:fontSpec.family,bold:boldOpt!==null?boldOpt:true,italic:italicOpt!==null?italicOpt:false,tc,hc,sc,sw,strokeOn,bc,bo,br,boxOn,lh,ls,wrapScale,dx,dy,scale,text,singleLine:singleOpt}
}
function adventSplitWords(str,isKm){
 const clean=String(str||'').trim()
 if(!clean)return []
 const lt=global.ReelsLocaleText
 if(lt&&(isKm||lt.hasKhmer(clean)))return lt.splitWords(clean)
 if(isKm||/[\u1780-\u17FF\u1000-\u109F]/.test(clean)){
  if(typeof Intl!=='undefined'&&typeof Intl.Segmenter==='function'){
   const out=[],seg=new Intl.Segmenter('km',{granularity:'word'})
   for(const p of seg.segment(clean)){
    const s=p.segment;if(!s)continue
    if(/^\s+$/.test(s)){if(out.length>0&&!out[out.length-1].endsWith(' '))out[out.length-1]+=' ';continue}
    if(!p.isWordLike&&out.length>0&&/^[។៕៖ៗ៘៙៚.,!?;:)\]}"'»]+$/.test(s))out[out.length-1]+=s
    else out.push(s)
   }
   return out.length?out:[clean]
  }
 }
 return clean.split(/\s+/).filter(Boolean)
}
function adventJoinTokens(toks,isKm){
 if(!toks.length)return ''
 const hasKm=/[\u1780-\u17FF\u19E0-\u19FF]/.test(toks.join(''))
 if(!hasKm)return toks.join(' ')
 let out=''
 for(let i=0;i<toks.length;i++){
  out+=(i===toks.length-1)?toks[i].trimEnd():toks[i]
 }
 return out
}
function adventSplitGraphemes(str,isKm){
 if(/[\u1000-\u109F]/.test(String(str||''))){
  if(global.VkBurmeseEngine?.splitBurmeseIntoSyllables)return global.VkBurmeseEngine.splitBurmeseIntoSyllables(String(str));
  return String(str).match(/(?:[\u1000-\u102A\u103F\u104A-\u104F]|[\u1040-\u1049]+|[^\u1000-\u109F])(?:[\u102B-\u103E\u1056-\u1059\u1062-\u1064\u1067-\u106D\u1071-\u1074\u1082-\u108D\u108F\u109A-\u109D]|(?:\u1039[\u1000-\u1021])|(?:\u103A[\u1037\u1038]?))*/g)||[String(str)];
 }
 const lt=global.ReelsLocaleText
 if(lt&&typeof lt.splitGraphemes==='function')return lt.splitGraphemes(str)
 if(isKm&&typeof Intl!=='undefined'&&typeof Intl.Segmenter==='function'){
  return Array.from(new Intl.Segmenter('km',{granularity:'grapheme'}).segment(_safeNfc(str||'')),g=>g.segment)
 }
 return Array.from(String(str||''))
}
function adventWrapText(measureFn,str,maxW,baseSize,opts={}){
 const isKm=Boolean(opts.isKm),maxLines=opts.maxLines||3,maxH=opts.maxH||0,lineRatio=opts.lineRatio||(isKm?1.48:1.18),lhScale=opts.lhScale||1,shrinkFloor=opts.shrinkFloor||0.62,wrapTrigger=opts.singleTolerance||1.22
 const raw=opts.singleLine?String(str??'').replace(/\s*\r?\n\s*/g,' ').trim():String(str??'')
 let lines
 if(raw.includes('\n')){
  const rawParts=raw.split(/\r?\n/)
  if(opts.singleLine){
   lines=rawParts
  }else{
   const calcH=lns=>{
    let mw0=1
    for(const ln of lns)mw0=Math.max(mw0,measureFn(ln,baseSize))
    let h0=Math.min(baseSize,baseSize*maxW/mw0)
    const sr=(isKm?Math.max(1.48,lineRatio):lineRatio)*lhScale
    if(maxH>0){
     const hf=lns.length===1?1.08:(1.08+(lns.length-1)*sr)
     if(h0*hf>maxH)h0=Math.max(12,maxH/hf)
    }
    return h0
   }
   const keepH=calcH(rawParts),budget=Math.max(rawParts.length,maxLines),splitParts=[]
   for(let pi=0;pi<rawParts.length;pi++){
    const part=rawParts[pi],pw=measureFn(part,baseSize)
    const remain=budget-splitParts.length-(rawParts.length-1-pi)
    if(part.trim()&&(pw>maxW/0.52||(remain>1&&pw>maxW*wrapTrigger))){
     const subMax=Math.max(2,Math.min(maxLines,remain))
     const sub=adventWrapText(measureFn,part,maxW,baseSize,{...opts,singleLine:false,maxLines:subMax})
     splitParts.push(...sub.lines)
    }else splitParts.push(part)
   }
   lines=(splitParts.length>rawParts.length&&calcH(splitParts)>keepH*1.04)?splitParts:rawParts
  }
 }else{
  const singleW=measureFn(raw,baseSize)
  if(opts.singleLine||singleW<=maxW*wrapTrigger||!raw.trim()){
   lines=[raw]
  }else{
   const toks=adventSplitWords(raw,isKm)
   if(toks.length<=1){
    if(singleW>maxW/shrinkFloor){
     const gs=adventSplitGraphemes(raw,isKm)
     lines=[];let cur=''
     for(const ch of gs){
      const cand=cur+ch
      if(cur&&measureFn(cand,baseSize)>maxW/shrinkFloor){lines.push(cur);cur=ch}else cur=cand
     }
     if(cur)lines.push(cur)
    }else lines=[raw]
   }else{
    let best2=null,bestScore=Infinity
    for(let k=1;k<toks.length;k++){
     const l1=adventJoinTokens(toks.slice(0,k),isKm),l2=adventJoinTokens(toks.slice(k),isKm)
     const w1=measureFn(l1,baseSize),w2=measureFn(l2,baseSize)
     const sc=Math.max(w1,w2)+Math.abs(w1-w2)*0.35+(w2>w1?(w2-w1)*0.25:0)
     if(sc<bestScore){bestScore=sc;best2=[l1,l2,Math.max(w1,w2)]}
    }
    if(best2&&(best2[2]<=maxW/shrinkFloor||maxLines<=2)){
     lines=[best2[0],best2[1]]
    }else{
     const targetW=Math.max(maxW,singleW/Math.min(maxLines,3)*1.08)
     lines=[];let curToks=[]
     for(const tok of toks){
      const cand=adventJoinTokens([...curToks,tok],isKm)
      if(curToks.length>0&&measureFn(cand,baseSize)>targetW&&lines.length<maxLines-1){
       lines.push(adventJoinTokens(curToks,isKm))
       curToks=[tok]
      }else curToks.push(tok)
     }
     if(curToks.length)lines.push(adventJoinTokens(curToks,isKm))
     if(lines.length===2&&best2){
      const lw=Math.max(measureFn(lines[0],baseSize),measureFn(lines[1],baseSize))
      if(best2[2]<lw)lines=[best2[0],best2[1]]
     }
    }
   }
  }
 }
 if(!lines.length)lines=['']
 let mw=1
 for(const ln of lines)mw=Math.max(mw,measureFn(ln,baseSize))
 let h=Math.min(baseSize,baseSize*maxW/mw)
 const stepRatio=(isKm?Math.max(1.48,lineRatio):lineRatio)*lhScale
 if(maxH>0){
  const heightFactor=lines.length===1?1.08:(1.08+(lines.length-1)*stepRatio)
  if(h*heightFactor>maxH)h=Math.max(12,maxH/heightFactor)
 }
 mw=1
 for(const ln of lines)mw=Math.max(mw,measureFn(ln,h))
 const step=h*stepRatio
 const totalH=lines.length===1?h:(h+(lines.length-1)*step)
 return {lines,h,mw,step,totalH,text:lines.join('\n')}
}
function adventMapWordsToLines(measureW,wordList,lines,step){
 const safeLines=Array.isArray(lines)&&lines.length?lines:['']
 const lineWidths=safeLines.map(ln=>measureW(ln))
 const mapped=[]
 let atLine=0,atPos=0
 for(const v of (wordList||[])){
  const rawW=String(v.word??''),trimW=rawW.trimEnd()
  let foundLine=-1,foundIdx=-1
  for(let li=atLine;li<safeLines.length;li++){
   const startAt=li===atLine?atPos:0
   let idx=rawW?safeLines[li].indexOf(rawW,startAt):-1
   if(idx<0&&trimW&&trimW!==rawW)idx=safeLines[li].indexOf(trimW,startAt)
   if(idx>=0){foundLine=li;foundIdx=idx;break}
  }
  if(foundLine<0){
   foundLine=Math.min(atLine,safeLines.length-1)
   foundIdx=Math.min(atPos,safeLines[foundLine].length)
  }
  const matchLen=rawW&&safeLines[foundLine].startsWith(rawW,foundIdx)?rawW.length:trimW.length
  const usedStr=safeLines[foundLine].slice(foundIdx,foundIdx+matchLen)
  const cleanWord=usedStr.trimEnd()||trimW||rawW
  atLine=foundLine
  atPos=foundIdx+usedStr.length
  const prefix=safeLines[foundLine].slice(0,foundIdx)
  const lw=lineWidths[foundLine]||0
  const px=measureW(prefix)
  const ww=measureW(cleanWord)
  const yOff=(foundLine-(safeLines.length-1)/2)*step
  mapped.push({...v,word:v.word,displayWord:cleanWord,li:foundLine,lineW:lw,xFromLeft:px,xLeft:px-lw/2,xCenter:px-lw/2+ww/2,w:ww,yOff})
 }
 return {lineWidths,words:mapped}
}
const jobs=new Map,ready=new Set,stills=new Map
function cached(key,make){
 if(!jobs.has(key))jobs.set(key,Promise.resolve().then(make).then(()=>ready.add(key)).catch(e=>{jobs.delete(key);throw e}))
 return jobs.get(key)
}
async function loadFontSpec(spec){
 if(host)return host.font(spec.family,spec.relPath||spec.altRel||null)
 const r2Base=base.replace(/\/advent\/?$/,'/r2/')
 let url=spec.relPath?r2Base+encodeURI(spec.relPath):(spec.isDefault||!spec.lookupApi?base+spec.family+'.ttf':null)
 if(!url&&spec.lookupApi&&typeof fetch==='function'){
  try{
   const resp=await fetch('/api/v1/fonts')
   if(resp.ok){
    const data=await resp.json(),fonts=data&&data.fonts||{},low=spec.family.toLowerCase()
    const entry=fonts[spec.family]||Object.entries(fonts).find(([k])=>k.toLowerCase()===low)?.[1]
    const rel=entry?.all_ttfs?.[0]||entry?.web_ttf
    if(rel)url=r2Base+encodeURI(rel)
   }
  }catch{}
 }
 if(!url)return
 const loaded=await new FontFace(spec.family,'url('+url+')',{weight:'100 900'}).load()
 document.fonts.add(loaded)
}
async function loadFont(lang){
 const spec=resolveFontSpec(null,lang)
 return loadFontSpec(spec)
}
'use strict';
const Carol=(()=>{
const {sin,cos,PI,sqrt,abs,pow,max,min,floor,exp}=Math,T=PI*2
const titles=[['雪落金牌','金箔祷词','丝绒缎带','随声点词','跃动词组','圣诞邮笺','双色切幕','烛光诗行','翻牌祝福','拆礼揭幕'],['积雪红牌','象牙纸签','聚光歌词','交错滑轨','玫瑰念珠','弧面鼓轮','片尾祷文','横向灯带','左右交接','卷轴经文'],['冬青双铃','冰花窗棂','彩灯花枝','金色圣堂','糖杖礼带','星轨金角'],['彗星绕框','飘雪回旋','飞升火星','散景光珠','节庆焰火','金粉涌泉']]
const combos=[[0,0,1],[1,3,0],[2,2,4],[3,5,3],[4,4,5],[5,0,2],[6,2,0],[7,3,2],[8,1,3],[9,4,4],[10,0,1],[11,2,4],[12,5,0],[13,4,3],[14,3,2],[15,1,1],[16,5,5],[17,2,0],[18,0,3],[19,3,5]]
const faces={vi:['BeVietnamPro-Bold','Lora-Bold','Montserrat-Bold'],km:['Battambang-Bold','Suwannaphum-Bold','KantumruyPro_wght'],my:['Noto Sans Myanmar UI ExtraBold','Noto Serif Myanmar Bold','Masterpiece Uni Round']}
const toName=n=>n<0?'关闭':titles[floor(n/10)][n%10]
const code=(i,j)=>'DRFP'[i]+String(j+1).padStart(2,'0')
const cap=t=>min(1,max(0,t)),smooth=t=>cap(t)**3*(10-15*cap(t)+6*cap(t)**2),out=t=>1-(1-cap(t))**4,mod=(v,m)=>(v%m+m)%m
const rand=i=>mod(sin(i*458.142+6.7)*49572.173,1),mix=(a,b,t)=>a+(b-a)*t
const white='#fffaf0',gold='#ffda82',ink='#170d18',cherry='#b3132c'
let c,clock,theta,km,face,rows,beat,cycle,cur,phase,stage,sprites=[],active,roll,sec,raw,prev,idx,ov={lh:1,ls:0,wrapScale:1,bold:true,italic:false,tc:null,hc:null,sc:null,sw:null,strokeOn:null,bc:null,bo:null,br:null,boxOn:null}
const CS=720/1080
const cTc=d=>ov.tc||d,cHc=d=>ov.hc||d,cAct=d=>ov.hc||ov.tc||d,cRad=d=>ov.br!=null?ov.br*CS:d,cFill=d=>ov.bc||d
const cBoxOp=fn=>{if(ov.boxOn===false)return;if(ov.bo!=null)layer(0,0,ov.bo/100,fn);else fn()}
function optBox(cx,cy,mw,mh,r=14*CS){
 if(ov.boxOn!==true)return
 const px=24,py=12*(.6+.4*ov.lh)
 box(cx-mw/2-px,cy-mh/2-py,mw+px*2,mh+py*2,cRad(r),hexRgba(ov.bc||'#181818',(ov.bo!=null?ov.bo:85)/100))
}
function layer(x,y,alpha,f,angle=0,sx=1,sy=sx){
 if(alpha<.002||abs(sx)<.00001||abs(sy)<.00001)return
 c.save();c.globalAlpha*=cap(alpha);c.translate(x,y);if(angle)c.rotate(angle);c.scale(sx,sy);f();c.restore()
}
function gradient(x,y,r,b,...a){let g=c.createLinearGradient(x,y,r,b);a.forEach((m,i)=>g.addColorStop(i/(a.length-1),m));return g}
function paint(bg,stroke,w=1){if(bg){c.fillStyle=bg;c.fill()}if(stroke){c.strokeStyle=stroke;c.lineWidth=w;c.stroke()}}
function box(x,y,w,h,r,bg,s,d){c.beginPath();c.roundRect(x,y,w,h,r);paint(bg,s,d)}
function rect(x,y,w,h,bg){c.fillStyle=bg;c.fillRect(x,y,w,h)}
function poly(pts,bg,col,width,close=true){c.beginPath();for(const p of pts)c.lineTo(...p);if(close)c.closePath();paint(bg,col,width)}
function line(pts,m,w=1){poly(pts,null,m,w,false)}
function dot(x,y,r,m){c.beginPath();c.arc(x,y,max(.01,r),0,T);paint(m)}
function glow(x,y,r,col='#ffc15577'){
 if(r<=.01)return;let g=c.createRadialGradient(x,y,0,x,y,r);g.addColorStop(0,col);g.addColorStop(1,col.slice(0,7)+'00');rect(x-r,y-r,r*2,r*2,g)
}
function spark(x,y,r,a=1,spin=0,m=white){
 if(r<.2||a<.004)return
 layer(x,y,a,()=>{if(r>4)glow(0,0,r*2.5,'#ffb84785');c.beginPath();c.moveTo(0,-r)
 for(let i=0;i<4;i++){c.quadraticCurveTo(0,0,r,0);c.rotate(PI/2)}
 c.closePath();paint(m)},spin)
}
function art(id,x,y,w,rot=0,anchor=.5){
 let b=sprites[id],h=w*b.height/b.width
 layer(x,y,1,()=>c.drawImage(b,-w/2,-h*anchor,w,h),rot)
}
function shadow(blur=0,dy=0,col='#140009aa'){c.shadowBlur=blur*c.canvas.width/720;c.shadowOffsetY=dy*c.canvas.width/720;c.shadowColor=col}
function clip(x,y,w,h){c.beginPath();c.rect(x,y,w,h);c.clip()}
function ribbonGold(h){return gradient(0,-h/2,0,h/2,'#fff8cb','#fffde6','#ffd768','#e59532','#fff09f')}
function stripe(w,y,p){let x=w*(p*2-1);line([[-w,y],[w,y]],gradient(-w,0,w,0,'#ffc66600',gold,white,gold,'#ffc66600'),1.65);spark(x,y,11,1,.49)}
function arch(points,col,w){c.beginPath();c.moveTo(...points[0]);for(let p of points.slice(1))if(p.length===4)c.quadraticCurveTo(...p);else c.lineTo(...p);paint(null,col,w)}
function snowflake(x,y,r,rot=0){
 layer(x,y,1,()=>{for(let j=0;j<6;j++){c.rotate(PI/3);line([[0,0],[0,r]],'#e9faff',r*.075);line([[-r*.245,r*.77],[0,r*.55],[r*.245,r*.77]],'#dffbff',r*.066);dot(0,r,r*.075,'#fff')}},rot)
}
function stripeAt(x,y,w,p){layer(x,y,1,()=>stripe(w,0,p))}
function ornament(x,y,r,red){
 rect(x-r*.235,y-r-5,r*.47,9,gold)
 let g=c.createRadialGradient(x-r*.34,y-r*.5,0,x,y,r)
 ;(red?['#fffdf8','#ff6d46','#b71625','#54001a']:['#fffef6','#ffdf79','#dea03e','#853309']).forEach((m,i)=>g.addColorStop(i/3,m))
 dot(x,y,r,g);spark(x-2,y-2,r*.64,.78)
}
function bulb(x,y,r,k,side){
 let a=.61+.39*cos(theta*5-k*.69+side)
 let col=['#ff5d48','#ffd881','#76ecca','#ffd356'][mod(k,4)]
 layer(x,y,1,()=>{glow(0,r,3.9*r,col+(a>.53?'6f':'35'));rect(-3,-2,6,7,'#836740');c.beginPath();c.ellipse(0,r*.89,r*.426,r*.715,0,0,T);paint(col);dot(-1,r*.77,1+a*2.45,white)},.19*sin(theta*3+k))
}
function border(s){
 let d=mod(s,1)*3864;return d<662?[29+d,36]:d<1932?[691,36+(d-662)*1208/1270]:d<2594?[691-d+1932,1244]:[29,1244-(d-2594)*1208/1270]
}
function fit(str,size=75,w=550,opts={}){
 const s=String(str??''),isKm=km||/[\u1780-\u17FF\u1000-\u109F]/.test(s)
 if(km)size*=.925
 const safeScale=max(1,ov.scale||1),dxPad=min(96,abs(ov.dx||0)*7.2)
 const effW=opts.ignoreSafeClamp?w*(ov.wrapScale||1):min(w*(ov.wrapScale||1),max(220,(620-2*dxPad-(opts.rotMargin||0))/safeScale))
 const effLs=isKm?0:(ov.ls||0)*CS
 if('letterSpacing' in c)c.letterSpacing=effLs?effLs+'px':'0px'
 const wt=(ov.italic?'italic ':'')+(ov.bold===false?'400 ':'700 ')
 const set=h=>{c.font=wt+h+'px "'+face+'", sans-serif'}
 const meas=(txt,h)=>{set(h);return c.measureText(txt).width}
 const res=adventWrapText(meas,s,effW,size,{
  isKm,maxLines:opts.maxLines||3,maxH:opts.maxH||0,
  singleLine:!!(opts.singleLine||ov.singleLine),singleTolerance:opts.singleTolerance||1.22,
  lhScale:ov.lh||1
 })
 set(res.h)
 const m=c.measureText(res.lines[0])
 return {h:res.h,w:res.mw,b:(m.actualBoundingBoxAscent-m.actualBoundingBoxDescent)/2,lines:res.lines,step:res.step,totalH:res.totalH,text:res.text}
}
function label(str,x,y,col=white,stroke=0,dark=ink){
 const effS=stroke===-1?0:(ov.strokeOn===false?0:(ov.strokeOn===true?(ov.sw!=null?ov.sw*CS:(stroke>0?stroke:5*CS)):stroke))
 const effD=ov.sc||dark
 const s=String(str??'')
 if(s.includes('\n')){
  const lines=s.split(/\r?\n/),fs=parseFloat((c.font.match(/(\d+(?:\.\d+)?)px/)||[])[1]||60),isKm=km||/[\u1780-\u17FF\u1000-\u109F]/.test(s),step=fs*(isKm?1.48:1.18)*(ov.lh||1),y0=y-((lines.length-1)/2)*step
  for(let li=0;li<lines.length;li++){
   if(effS>0){c.strokeStyle=effD;c.lineWidth=effS;c.strokeText(lines[li],x,y0+li*step)}
   c.fillStyle=col;c.fillText(lines[li],x,y0+li*step)
  }
  return
 }
 if(effS>0){c.strokeStyle=effD;c.lineWidth=effS;c.strokeText(s,x,y)}
 c.fillStyle=col;c.fillText(s,x,y)
}
function textplate(str,y,col=white,maxW=551,size=78,stroke=0,opts={}){
 let m=fit(str,size,maxW,opts);label(m.text,0,y+m.b,col,stroke);return m
}
function jewelPlate(w,b,red=true,r=16){
 if(ov.boxOn===false)return
 cBoxOp(()=>{
  const rr=cRad(r)
  let g=cFill(red?gradient(0,-b,0,b,'#f9524b','#cc1224','#ae061d','#730219','#ba0e24'):gradient(0,-b,0,b,'#176857','#0b462f','#003d33','#042829'))
  shadow(18,11);box(-w,-b,w*2,b*2,rr,g,'#ffce80',2.6);shadow()
  box(-w+6,-b+6,w*2-12,b*2-12,max(1,rr-5),null,'#ffeda66e',1.3)
 })
}
function ice(w,b,t=1){
 if(ov.boxOn===false)return
 let a=[],m=[]
 for(let i=-w+6;i<=w-6;i+=2){
  a.push([i,-b+sin(i*.054)*2.3+cos(i*.21)+2])
  m.unshift([i,-b+10+sin(i*.073)*1.6+cos(i*.253)*.87+9*max(0,sin(i*.051))**19])
 }
 layer(0,-9*(1-t),t,()=>{shadow(3,2);poly([...a,...m],gradient(0,-b-2,0,-b+20,'#fff','#fff','#9dd2ef'));shadow()})
}
function words(a,m){
 if(m&&m.lines)return adventMapWordsToLines(t=>c.measureText(t).width,a.words,m.lines,m.step||m.h*1.18)
 let at=0;return {lineWidths:[c.measureText(a.text).width],words:a.words.map(v=>{let i=a.text.indexOf(v.word,at);if(i<0)i=at;at=i+v.word.length
  const lw=c.measureText(a.text).width,px=c.measureText(a.text.slice(0,i)).width,ww=c.measureText(v.word).width
  return {...v,displayWord:v.word,li:0,lineW:lw,xFromLeft:px,xLeft:px-lw/2,xCenter:px-lw/2+ww/2,w:ww,yOff:0}
 })}
}
function karaoke(a,y,m,base,fg,stroke=0){
 label(m.text,0,y+m.b,base,stroke)
 const lines=m.lines||[a.text],step=m.step||m.h*1.18,mapped=words(a,m).words
 for(let li=0;li<lines.length;li++){
  const lw=c.measureText(lines[li]).width,lWords=mapped.filter(v=>v.li===li)
  let x=0
  for(const v of lWords){
   const d=smooth((sec-v.start+.06)/(v.end-v.start+.045))
   if(sec>=v.start-.06)x=v.xFromLeft+d*v.w
  }
  if(x>0){
   const ly=y+(li-(lines.length-1)/2)*step,bandH=max(step*1.06,m.h*1.45*(ov.lh||1)+28)
   const ch=lines.length===1?max(196,bandH+32):max(m.h*1.85,step+24)
   layer(0,0,1,()=>{clip(-lw/2-12,ly-ch/2,x+12+(x>=lw-.2?12:0),ch);label(lines[li],0,ly+m.b,fg,-1)})
  }
 }
}
function overline(a,y,size,maxw,col){
 const m=fit(a.text,size,maxw,{maxH:175})
 optBox(0,y,m.w,m.totalH||m.h)
 const mapped=words(a,m).words
 for(let q of mapped){
  let t=sec-q.start+.19,k=out(t/.313)
  layer(q.xCenter,y+q.yOff+(1-k)*28,cap(t/.16),()=>{shadow(9,5);label(q.displayWord,0,m.b,col,6);shadow()},0,1+.079*sin(PI*k))
 }
}
function hang(w,y,t){
 for(let s of [-1,1]){
  let x=s*w*.792,d=sin(theta*5+s)*.087
  layer(x,y,1,()=>{line([[0,0],[0,55]],gold,2);dot(0,-1,5,'#5a290e');dot(0,-1,3,gold);ornament(0,58,13,s>0)},d+t*s*.16)
 }
}
function paper(w,h,col='#fff4dc'){
 if(ov.boxOn===false)return
 cBoxOp(()=>{
  const rr=cRad(5)
  shadow(19,10);box(-w,-h,2*w,2*h,rr,cFill(col),'#f8ce86',2);shadow()
  box(6-w,6-h,2*w-12,2*h-12,max(1,rr-2),null,'#a87545',1.3)
 })
}
function cueLead(i){
 if(!custom)return .22
 const cur=rows[i],nxt=rows[i+1]?.start??cycle+rows[0].start
 const cueDur=max(.2,nxt-cur.start)
 const prevEnd=i>0?rows[i-1].end:cur.start-.22
 const gap=max(0,cur.start-prevEnd)
 return min(.22,cueDur*.14,max(.035,gap+.04))
}
function phrase(n){
 let a=rows[idx],str=a.text,leadIn=cueLead(idx),nextIdx=idx+1<rows.length?idx+1:0,leadOut=cueLead(nextIdx)
 let nextStart=rows[idx+1]?.start??cycle+rows[0].start,cueDur=max(.2,nextStart-a.start)
 let age=sec-a.start+leadIn,ex=nextStart-sec-leadOut
 let fadeInDur=custom?min(.135,max(.035,cueDur*.12)):.135
 let fadeOutDur=custom?min(.22,max(.035,cueDur*.14)):.22
 let gapNext=custom?((idx===rows.length-1&&rows._contNext)?0:max(0,nextStart-a.end)):1,gapPrev=custom&&idx>0?max(0,a.start-rows[idx-1].end):1
 let ev=custom&&gapNext<.08?(.48+.52*smooth(ex/fadeOutDur)):smooth(ex/fadeOutDur)
 let enAlpha=custom&&gapPrev<.08?(.48+.52*smooth(age/fadeInDur)):smooth((age+(custom?.04:0))/fadeInDur)
 let en=out(age/.41),rise=age<=0?0:sin(PI*cap(age/.42)),sign=idx%2?1:-1
 const b=(km?81:67)*(.6+.4*(ov.lh||1))
 if(n===8){
  let old=rows[mod(idx-1,4)],w=293,mh=max(fit(str,74,524,{maxLines:2}).totalH||74,fit(old.text,74,524,{maxLines:2}).totalH||74),h=max(b+14,mh/2+16),t=cap(age/.46)
  if(ov.boxOn!==false){
   for(let s of [-1,1]){line([[s*223,-217],[s*223,0]],'#f1c673',2.5);spark(s*223,-192,11)}
   cBoxOp(()=>box(-w-10,-h-9,w*2+20,2*h+22,cRad(22),cFill('#281714'),gold,3))
  }
  function half(st,side,sc=1){
   layer(0,0,1,()=>{clip(-w-3,side<0?-h-2:0,2*w+6,h+2)
    if(ov.boxOn!==false)cBoxOp(()=>box(-w,-h,2*w,h*2,cRad(14),cFill(gradient(0,-h,0,h,'#e9bc7c','#ffebbe','#fff8e7','#f9e1b8'))))
    textplate(st,0,cTc('#901831'),524,74,0,{maxLines:2,maxH:h*2-18})
    if(ov.boxOn!==false&&sc<1)rect(-w,-h,2*w,2*h,'rgba(62,19,0,'+(.6*(1-sc))+')')
   },0,1,sc)
  }
  half(str,-1);half(t<.5?old.text:str,1)
  if(t<.5)half(old.text,-1,cos(t*PI));else if(t<1){half(old.text,1);half(str,1,-cos(t*PI))}
  if(ov.boxOn!==false){
   line([[-w,0],[w,0]],'#43150663',1.9)
   for(let s of [-1,1]){box(w*s-9,-18,18,36,5,ov.hc||ribbonGold(31));dot(223*s,-h+12,6,'#82460e')}
  }
  art(8,0,-h-9,153,.031*sin(theta*4))
  return
 }
 if(n===1||n===6||n===7){
  let k=idx<2?0:2,u=rows[k],v=rows[k+1],e=(rows[k+2]?.start??cycle+rows[0].start)-sec-cueLead(k+2<rows.length?k+2:0)
  let q=smooth(e/(custom?min(.32,max(.06,(v.end-u.start)*.14)):.32)),f=sec-u.start+cueLead(k)
  const baseY=(km?75:63)*(ov.lh||1),baseGap=baseY*2
  let m0=n===1?fit(u.text,73,552,{maxLines:3}):n===6?fit(u.text,77,494,{maxLines:3}):fit(u.text,75,554,{maxH:175})
  let m1=n===1?fit(v.text,99,552,{maxLines:3}):n===6?fit(v.text,77,494,{maxLines:3}):fit(v.text,85,554,{maxH:175})
  const multi=m0.lines.length>1||m1.lines.length>1
  let h0=(km?73:61)*(.6+.4*(ov.lh||1)),h1=h0,extra=0
  if(n===6&&multi){
   h0=max(h0,(m0.totalH||m0.h)/2+16);h1=max(h1,(m1.totalH||m1.h)/2+16)
   extra=max(0,h0+h1+18-baseGap)
  }else if(multi){
   extra=max(0,(m0.totalH+m1.totalH)*.58+(n===7?38:26*(ov.lh||1))-baseGap)
  }
  const ys=[-baseY-extra*.45,baseY+extra*.55]
  layer(0,-54*(1-q),q,()=>{
   for(let [j,a] of [u,v].entries()){
    let tt=sec-a.start+cueLead(k+j),p=out(tt/.48),y=ys[j]
    if(n===1){
     layer(0,y+34*(1-p),smooth(tt/.28),()=>{
      let m=fit(a.text,j?99:73,552,{maxLines:3})
      optBox(0,0,m.w,m.totalH||m.h)
      shadow(17,8);label(m.text,0,m.b,j?(ov.hc||ov.tc||ribbonGold(m.h)):cTc(white),6);shadow()
      let s=cap(tt/1.14),ch=max(158,(m.totalH||m.h)+40)
      layer(0,0,.83,()=>{clip(-m.w/2-8,-ch/2,m.w+16,ch);let x=mix(-m.w*.76,m.w*.76,s)
       label(m.text,0,m.b,gradient(x-72,-40,x+72,40,'#fffde000','#ffffff','#fffde000'),-1)})
     })
    }else if(n===6){
     layer(0,y,smooth(tt/.18),()=>{
      let m=fit(a.text,77,494,{maxLines:3}),w=m.w/2+37,h=j?h1:h0,s=j?1:-1
      layer(0,0,1,()=>{clip(s===1?-w:w-2*w*p,-h-4,2*w*p+1,2*h+8)
       if(ov.boxOn!==false)cBoxOp(()=>box(-w,-h,w*2,h*2,cRad(8),cFill(j?'#fff6de':'#a80b28'),gold,2))
       label(m.text,s*61*(1-p),m.b,j?cAct('#9a071e'):cTc(white))
      })
      spark(s*(2*p-1)*w,0,21*(1-p),1)
     },-.048)
    }else{
     overline(a,y,j?85:75,554,j?cAct('#ffdf80'):cTc(white))
    }
   }
   if(n===1){
    let r=out((sec-v.start+.06)/1.1),w=248,arcY=multi?ys[1]+m1.totalH/2+44*(ov.lh||1):155*(ov.lh||1),topY=multi?ys[0]-m0.totalH/2-36*(ov.lh||1):-139*(ov.lh||1)
    let pts=Array.from({length:91},(_,i)=>[-w+i*w/45,arcY-20*sin(i/90*PI)-i*.155])
    for(let k=1;k<91*r&&k<91;k++)line([pts[k-1],pts[k]],gold,1+5*sin(PI*k/90))
    spark(...pts[floor(r*90)],18,r?1-.85*r**10:0,theta*2)
    stripeAt(0,topY,135,out(f/.98))
   }
   if(n===7){let v7=out(f/.57),midY=extra>0?(ys[0]+m0.totalH/2+ys[1]-m1.totalH/2)/2:0,artY=extra>0?ys[0]-m0.totalH/2-110:-172;stripeAt(0,midY,206,.5+.45*sin(theta*2));art(12,0,artY+(1-v7)*23,111,.012*sin(theta*3));glow(0,artY-38,44+8*sin(theta*14),'#ff902e77')}
  })
  return
 }
 layer(0,(1-en)*43-(1-ev)*42,ev*enAlpha,()=>{
  if(n===0){
   let m=fit(str,78,508),w=m.w/2+36,hb=m.lines.length>1?max(b,(m.totalH||m.h)/2+16):b
   layer(0,0,1,()=>{jewelPlate(w,hb);ice(w,hb,en);shadow(6,4);karaoke(a,5,m,cTc(white),cHc('#ffdd64'),4);shadow()
    art(8,-w+29,-hb-2,97,-.24-.13*rise)
    hang(w,hb,1-en)
    for(let k=0;k<26;k++){let v=cap(age*1.79-rand(k)*.23)
     if(v<1)dot((rand(k+5)-.5)*1.77*w,-hb-105*(1-v)**2,1+2*rand(k+21),'#fff')}
   },0,.8+.2*en+.035*rise,.88+.12*en+.078*rise)
  }
  if(n===2){
   let m=fit(str,76,475),w=m.w/2+35,hb=m.lines.length>1?max(b,(m.totalH||m.h)/2+16):b
   if(ov.boxOn!==false)for(let s of [-1,1])layer(s*(w-28),18,1,()=>{
    cBoxOp(()=>{
     poly([[0,-hb+4],[92,-hb+12],[65,0],[97,hb],[0,hb+6]],cFill(gradient(0,0,98,0,'#53061a','#ae0820','#620413')),gold,2)
     poly([[0,hb+6],[28,hb-16],[-13,hb-24]],cFill('#490016'))
    })
   },0,s*out(age/.4),1)
   layer(0,0,1,()=>{
    clip(-w*en-4,-hb-5,2*w*en+8,2*hb+10)
    jewelPlate(w,hb,true,8);shadow(6,4);label(m.text,0,m.b,cTc('#fff7d9'));shadow()
    if(ov.boxOn!==false){let x=mix(-w-122,w+122,cap(age/.98));rect(-w,-hb,2*w,2*hb,gradient(x-92,-50,x+92,50,'#fff2c500',ov.hc?ov.hc+'aa':'#ffddad47','#fff2c500'))}
   })
   art(8,0,-hb,144*en,.055*sin(theta*4))
  }
  if(n===3){
   let m=fit(str,74,524),w=m.w/2+38,hb=m.lines.length>1?max(b,(m.totalH||m.h)/2+16):b
   if(ov.boxOn!==false)cBoxOp(()=>box(-w,-hb,w*2,hb*2,cRad(hb),cFill('#100f20ce'),'#ffe6ad60',2))
   const mapped=words(a,m).words,f0=mapped[0]
   let l=f0?f0.xLeft-5:-m.w/2,r=l,hy=f0?f0.yOff:0
   for(let v of mapped){
    let p=smooth((sec-v.start+.139)/.248);l=mix(l,v.xLeft-5,p);r=mix(r,v.xLeft+v.w+5,p);hy=mix(hy,v.yOff,p)
   }
   const ph=m.lines.length>1?min(hb-11,(m.step||m.h*1.18)*.52):hb-11
   if(r>l)box(l,hy-ph,r-l,ph*2,cRad(27),ov.hc||gradient(0,hy-ph,0,hy+ph,'#fff1a3','#ffb33d'))
   label(m.text,0,m.b,cTc(white))
   layer(0,0,1,()=>{clip(l,hy-ph-6,r-l,ph*2+12);label(m.text,0,m.b,ov.hc?'#141414':cTc('#3c190d'),-1)});spark(r,hy-ph+6,12,1,theta)
  }
  if(n===4){
   const isKmStr=km||/[\u1780-\u17FF\u1000-\u109F]/.test(str)
   let lines=a.words.length<=4?a.words:Array.from({length:4},(_,k)=>{let q=a.words.slice(floor(k*a.words.length/4),floor((k+1)*a.words.length/4));return {word:adventJoinTokens(q.map(z=>z.word),isKmStr),start:q[0].start,end:q[q.length-1].end}})
   const wms=lines.map(v=>fit(String(v.word||'').trimEnd(),lines.length<=2?113:93,530,{maxLines:2}))
   const stepY=max(99*(ov.lh||1),max(...wms.map(wm=>wm.totalH||wm.h))+16)
   lines.forEach((v,j)=>{
    let now=sec-v.start+leadIn,into=out(now/.33),leaving=smooth((sec-(lines[j+1]?.start??cycle)+.146)/.213)
    let y=(j-(lines.length-1)/2)*stepY,wTxt=String(v.word||'').trimEnd()
    layer((1-into)*119*(j%2?-1:1),y,j===0?1:cap((now+.04)/.19),()=>{
     let wm=wms[j]
     optBox(0,0,wm.w,wm.totalH||wm.h)
     shadow(14,7);textplate(wTxt,0,leaving>.5?cTc(white):cAct(j%2?'#ffda4a':'#acffe5'),530,lines.length<=2?113:93,10,{maxLines:2});shadow()
     if(leaving<.3){let w=wm.w*.5;for(let s of [-1,1])spark(s*(w+29),-9,14,into,theta*2)}
    },(1-into)*sign*.117,.77+.23*into-.205*leaving+.093*sin(PI*into))
   })
  }
  if(n===5){
   let m=fit(str,67,500),w=283,h=m.lines.length>1?max(b+39,(m.totalH||m.h)/2+24):b+39
   paper(w,h);if(ov.boxOn!==false)for(let s of [-1,1]){
    for(let k=-15;k<=15;k++)dot(k*17.5,h*s*.883,1.85,'#ba966e')
    for(let k=-5;k<=5;k++)dot(s*269,k*14,1.85,'#ba966e')
   }
   layer(0,0,1,()=>{clip(-253,-h,509*out(age/.74),h*2);label(m.text,0,m.b,cTc('#70201c'))})
   line([[-128,h-29],[128,h-29]],ov.hc||'#af8345',ov.hc?2.5:1)
   art(17,-240,-h+13,118,-.29)
   let u=out((age-.318)/.24);layer(224,h-10,u,()=>{dot(0,0,41,'#851024');dot(0,0,35,ov.hc||cherry);box(-29,-29,58,58,29,null,'#ffae58',1.6);art(15,0,0,44)},-.36,1.82-.82*u)
  }
  if(n===9){
   let m=fit(str,76,508),w=m.w/2+39,hb=m.lines.length>1?max(b,(m.totalH||m.h)/2+16):b,q=out((age-.087)/.573)
   jewelPlate(w,hb,false,18)
   label(m.text,0,m.b,cTc(white))
   if(ov.boxOn!==false)for(let s of [-1,1])layer(0,0,1,()=>{
    clip(0,-hb-1,w+3,hb*2+2);let x=q*w
    if(x<w){box(x,-hb,w,hb*2,cRad(12),cFill(gradient(0,-hb,0,hb,'#fc4943','#930419','#d7282e')));rect(x,-hb,14,2*hb,ov.hc||gold)}
    for(let k=0;k<13;k++){let r=cap(age*.983-rand(k)*.31)
     spark(w*r*1.09,-sin(r*PI)*(78+rand(k+9)*99)+65*r,3+8*rand(k+4),sin(r*PI),r*4,ov.hc||white)}
   },0,s,1)
   art(8,0,-q*(hb+9),157-35*q,.163*sin(q*PI))
  }
 },n===2?sign*.04+.014*sin(theta*3):n===5?sign*.051+.128*(1-en):0)
}
function marquee(n){
 const y=0
 if(n===17){
  let h=(km?74:61)*(.6+.4*(ov.lh||1))
  layer(0,y,1,()=>{
   jewelPlate(316,h,false,5);clip(-308,-h,616,h*2)
   const flat=s=>{const t=String(s??'').trim();if(!t)return ' ';return t.includes('\n')?t.replace(/\r?\n+/g,(km||/[\u1780-\u17FF\u1000-\u109F]/.test(t))?'':' '):t}
   let metrics=rows.map(q=>fit(flat(q.text),60,3600,{singleLine:true,ignoreSafeClamp:true})),w=metrics.reduce((v,m)=>v+m.w+104,0)
   let x=107-mod(sec/cycle,1)*w
   for(let j=-1;j<=1;j++){let l=x+j*w
    rows.forEach((a,k)=>{let m=fit(flat(a.text),60,3600,{singleLine:true,ignoreSafeClamp:true});label(m.text,l+m.w/2,m.b,k%2?cAct(gold):cTc(white));spark(l-51,0,17,1,theta*2);l+=m.w+104})
   }
  });art(8,0,-h,141,.055*sin(theta*3));return
 }
 let step=(km?155:132)*(ov.lh||1)
 if(n===12||n===14||n===16)step=(km?148:124)*(ov.lh||1)
 if(n===19){
  step=(km?146:131)*(ov.lh||1);paper(277,step*1.693)
  if(ov.boxOn!==false)for(let s of [-1,1]){
   let y=s*step*1.69;box(-294,y-14,588,28,12,gradient(0,y-14,0,y+14,'#81370d','#ffe4a0','#b36116','#4e1906'))
   for(let k of [-1,1])dot(k*293,y,18,'#b37a39')
  }
 }
 if(n===14){
  let y=-(mod(roll,1)-.5)*step
  line([[-247,-244],[-247,244]],gradient(0,-244,0,244,'#ffd47100',gold,white,gold,'#ffd47100'),2)
  for(let i=-14;i<15;i++){let b=y+i*step/6;if(abs(b)<238)dot(-247,b,4.7,white)}
 }
 let index=n===16?4*mod((sec-rows[0].start)/cycle,1):roll
 if(n===19)index=roll
 let list=[]
 for(let i=-2;i<=6;i++){
  let d=i-index
  if(abs(d)>2.1)continue
  list.push({d,a:rows[mod(i,4)],i})
 }
 list.sort((a,b)=>abs(b.d)-abs(a.d))
 for(let {d,a,i} of list){
  let b=abs(d),f=smooth(1-b),v=smooth((1.956-b)/.983)
  if(!v)continue
  let left=i%2?-1:1
  let x=n===13?left*(35+33*b):n===18?left*b*98:0
  let y=d*step
  let sc=.836+.164*f,sy=sc,alpha=v*(.556+.444*f)
  if(n===11){sc=sy=.91+.079*f;alpha=v*(.757+.243*f);y*=.969}
  if(n===12){alpha=v*(.357+.643*f);sc=sy=.76+.24*f}
  if(n===14){sc=sy=1;alpha=v*(.61+.39*f)}
  if(n===15){y=sin(d*.873)*step*1.237;sc=.79+.21*f;sy=sc*max(.141,cos(d*.934))}
  if(n===16){alpha=v*(.68+.32*f);sc=sy=.939+.061*f}
  if(n===19){alpha=smooth((1.646-b)/.514)*(.57+.43*f);sc=sy=1}
  layer(x,y,alpha,()=>{
   let width=n===14?min(448,211+(310-min(96,abs(ov.dx||0)*7.2))/max(1,ov.scale||1)):n===13?451:n===19?479:505
   let m=fit(a.text,(n===14?63:n===16?65:71)*(km?1:.792+.208*f),width,{maxH:step*.92}),w=m.w/2+32,h=step*.469
   if(n===10){
    jewelPlate(w,h,true,17);ice(w,h);shadow(5,4);label(m.text,0,m.b+4,f>.5&&ov.hc?ov.hc:cTc(white),5);shadow()
    if(f>.4)for(let s of [-1,1])spark(s*(w-8),-h+7,13,f,theta*3)
   }
   if(n===11){
    if(ov.boxOn!==false)cBoxOp(()=>box(-w,-h,w*2,h*2,cRad(4),cFill('#fff6e4'),'#722231',2.1))
    label(m.text,0,m.b,f>.48?cAct('#ac1128'):cTc('#25151a'))
    if(ov.boxOn!==false&&f>.01)rect(-w+8,-h+9,5,2*(h-9)*f,cherry)
   }
   if(n===12||n===16){
    optBox(0,0,m.w,m.totalH||m.h)
    shadow(15,7,'#040616');label(m.text,0,m.b,cTc(white),9);shadow()
    layer(0,0,f,()=>{
     if(n===12)karaoke(a,0,m,cTc('#fff9f1'),cHc('#ffdf49'))
     else label(m.text,0,m.b,ov.hc||ov.tc||ribbonGold(m.h))
    })
   }
   if(n===13){
    let l=left<0?-235+w:235-w
    layer(l,0,1,()=>{
     if(ov.boxOn!==false)cBoxOp(()=>box(-w,-h+4,2*w,2*h-8,cRad(22),cFill(left<0?'#115046':'#940d25'),'#ffcf7b',2))
     label(m.text,0,m.b,f>.5&&ov.hc?ov.hc:cTc(white))
     if(f>.5)art(left<0?4:1,left*(w-6),-h+17,65,left*.296)})
   }
   if(n===14){
    dot(-247,0,12,gold);dot(-247,0,8,'#a5192a');if(f>.2){glow(-247,0,38,'#ffc449ad');spark(-247,0,21,f,theta)}
    optBox(m.w/2-211,0,m.w,m.totalH||m.h)
    shadow(8,4);label(m.text,m.w/2-211,m.b,cTc(white),7);shadow()
    layer(0,0,f,()=>label(m.text,m.w/2-211,m.b,cAct('#ffdf79')))
   }
   if(n===15){
    if(ov.boxOn!==false)cBoxOp(()=>box(-283,-h,566,h*2,cRad(22),cFill(gradient(0,-h,0,h,'#6585a7','#192941','#0f182d','#213754')),gold,2))
    for(let s of [-1,1])dot(s*268,0,4,gold)
    label(m.text,0,m.b,f>.46?(ov.hc||ov.tc||ribbonGold(m.h)):cTc(white))
   }
   if(n===18){
    layer(0,0,1,()=>{
     if(ov.boxOn!==false)cBoxOp(()=>box(-w,-h+3,w*2,h*2-6,cRad(h),cFill('#1d1021ca'),'#ffe1b08a',1.9))
     label(m.text,0,m.b,cTc(white))
     layer(0,0,f,()=>{clip(-w,-h,w*2*f,h*2);if(ov.boxOn!==false)box(-w,-h+3,w*2,h*2-6,cRad(h),ov.hc||'#ffdc73');label(m.text,0,m.b,ov.hc?'#141414':(ov.tc&&!ov.hc?ov.tc:'#480d11'))})
    })
   }
   if(n===19){
    label(m.text,0,m.b,cTc('#4b2514'))
    layer(0,0,f,()=>{label(m.text,0,m.b,cAct(cherry));line([[-w+31,h-4],[w-31,h-4]],'#b83d2b',2)})
   }
  },n===13?.023*left:n===18?left*b*.071:0,sc,sy)
 }
 if(n===12||n===16)for(let s of [-1,1])stripeAt(0,s*step*.543,267,.5+.46*sin(theta*2+s))
 if(n===19)art(8,0,-step*1.679,148,.041*cos(theta*3))
}

const more=[['圣火铸字','天幕启封','圣痕重音','破晓双行','金线祈祷','荣光印章'],['光墙推进','圣阶升降','赤金领读','圣卷对开','星轨接句','十字接力'],['烈焰圣架','蓝焰穹顶','红金圣幡','玫瑰花窗','圣翼流光','晨曦山巅'],['金焰冲顶','雷光传导','圣火陨落','星屑聚架','羽光环流','破晓飞金']]
more.forEach((v,k)=>titles[k].push(...v))
for(let k=0;k<12;k++)combos.push([20+k,6+k%6,6+(k+(k>5?2:0))%6])
const groupId=n=>n<20?floor(n/10):floor((n-20)/6)
const localId=n=>n<20?n%10:10+(n-20)%6
const subAt=(tab,i)=>i<10?tab*10+i:20+tab*6+i-10
let crest,force=1
function shineCross(x,y,h,col='#ffe783',a=1,rot=0){
 layer(x,y,a,()=>{
  let g=gradient(0,-h*.34,0,h*.66,col,white,col)
  glow(0,0,h*.55,col+'57');box(-h*.057,-h*.34,h*.114,h,.04*h,g);box(-h*.312,-.049*h,h*.624,h*.107,.036*h,g)
 },rot)
}
function lens(x,y,w,col,a=1){
 layer(x,y,a,()=>{glow(0,0,w*.43,col+'54');layer(0,0,1,()=>glow(0,0,w,col+'77'),0,1,.048)
 line([[-w,0],[w,0]],gradient(-w,0,w,0,col+'00',col,white,col,col+'00'),1.9)
 spark(0,0,w*.114,.94)
 })
}
function pathBeam(pts,p,m='#ffb83f',size=4){
 let l=[0]
 for(let i=1;i<pts.length;i++)l.push(l[i-1]+Math.hypot(pts[i][0]-pts[i-1][0],pts[i][1]-pts[i-1][1]))
 const total=l.at(-1)
 let pt=x=>{x=cap(x)*total;let k=1;while(k<l.length-1&&x>l[k])k++
 let u=(x-l[k-1])/(l[k]-l[k-1]||1);return pts[k].map((a,j)=>mix(pts[k-1][j],a,u))}
 let head=pt(p)
 for(let k=0;k<17;k++){let s=1-k/17,b=pt(p-.011*k)
  line([b,pt(p-.011*(k+1))],m,max(.45,size*s));glow(...b,size*(2+s),m+'50')}
 glow(...head,33,m+'b5');spark(...head,17,1,theta*2)
}
function halo(x,y,r,col,n=44){
 layer(x,y,1,()=>{
  glow(0,0,r*1.56,col+'59')
  for(let i=0;i<n;i++){
   c.rotate(T/n)
   let l=r*(.7+.41*rand(i)+.09*cos(theta*4+i)+.15*beat)
   poly([[-r*.035,0],[0,-l],[r*.051,0]],gradient(0,0,0,-l,col+'a8',col+'08'))
  }
 },theta*T*10/n/T)
}
function circ(x,y,r,col,width,start=0,end=T){
 c.beginPath();c.arc(x,y,r,start,end);paint(null,col,width)
}
function crossWords(n){
 const j=n-20,a=rows[idx],leadIn=cueLead(idx),nextIdx=idx+1<rows.length?idx+1:0,leadOut=cueLead(nextIdx)
 const nextStart=rows[idx+1]?.start??cycle+rows[0].start,cueDur=max(.2,nextStart-a.start)
 const age=sec-a.start+leadIn,end=nextStart-leadOut-sec,t=out(age/.37)
 const fadeInDur=custom?min(.115,max(.035,cueDur*.12)):.115
 const fadeOutDur=custom?min(.176,max(.035,cueDur*.14)):.176
 const gapNext=custom?((idx===rows.length-1&&rows._contNext)?0:max(0,nextStart-a.end)):1,gapPrev=custom&&idx>0?max(0,a.start-rows[idx-1].end):1
 const exit=custom&&gapNext<.08?(.48+.52*smooth(end/fadeOutDur)):smooth(end/fadeOutDur)
 const enter=custom&&gapPrev<.08?(.48+.52*cap(age/fadeInDur)):cap((age+(custom?.04:0))/fadeInDur)
 const h=(km?83:69)*(.6+.4*(ov.lh||1))
 if(j>=6)return scrollX(j)
 layer(0,0,exit*enter,()=>{
  let m=fit(a.text,82,(j===0||ov.singleLine)?566:523,j===0?{singleLine:true}:{}),w=m.w/2+29,halfH=m.lines.length>1?max(h,(m.totalH||m.h)/2+16):h
  if(j===0){
   let q=out(age/.62)
   if(ov.boxOn!==false)for(let s of [-1,1])layer(0,0,1,()=>{
    cBoxOp(()=>{
     poly([[0,-halfH],[w*q-12,-halfH],[w*q,0],[w*q-12,halfH],[0,halfH]],cFill(gradient(0,0,w,0,'#280b12e6','#601620d6','#b53407b0')))
     line([[0,-halfH],[w*q-12,-halfH],[w*q,0],[w*q-12,halfH],[0,halfH]],gold,2.2)
    })
    spark(w*q,0,18,1,theta)
   },0,s,1)
   layer(0,0,1,()=>{clip(-w*q,-halfH,2*w*q,halfH*2);shadow(11,6);karaoke(a,0,m,cTc(white),cHc('#ffdb65'),6);shadow()})
   for(let i=0;i<42;i++){
    let u=cap(age*1.19-rand(i)*.144),x=(i%2?1:-1)*w*(.17+.88*out(u)),y=sin(PI*u)*(rand(i+3)-.5)*353
    spark(x,y,3+8*rand(i+6),1-u,u*4)
   }
   shineCross(0,-halfH-22,57,gold);lens(0,-halfH,169,'#ffb338',.91)
  }
  if(j===1){
   let q=smooth(age/.482)
   layer(0,0,1,()=>{
    optBox(0,0,m.w,m.totalH||m.h)
    shadow(12,6);label(m.text,0,m.b,cTc('#f5fdff'),8,'#102039');shadow()
    layer(0,0,1,()=>{let v=mix(-w,w,out(age/1.65));clip(-w,-halfH,v+w,halfH*2);label(m.text,0,m.b,cAct('#88ebff'),-1)})
    for(let s of [-1,1]){
     let x=s*(w*q);let w0=w*(1-q)
     if(w0>.1)box(min(x,s*w),-halfH,w0,2*halfH,2,gradient(0,-halfH,0,halfH,'#143573','#08172d','#195782'))
     layer(x,0,1,()=>{line([[0,-halfH],[0,halfH]],'#a9fbff',4);lens(0,0,44+62*(1-q),'#64bcff')})
    }
   })
   for(let i=0;i<21;i++){let k=i/20,v=1-abs(k-.5)*1.43
    let s=12+26*v*(.5+.5*cos(theta*13+i))**3
    line([[(k-.5)*214,halfH+33-s/2],[(k-.5)*214,halfH+33+s/2]],'#8defff',4)}
  }
  if(j===2){
   let ws=words(a,m).words,stem=m.w*.5,wh=m.lines.length>1?min(h,(m.step||m.h*1.18)*.46):h
   for(let v of ws){
    let dt=sec-v.start+.155,k=out(dt/.323),q=smooth((v.end-sec+.14)/.25)
    layer(v.xCenter,v.yOff-34*(1-k),cap(dt/.139),()=>{
     if(ov.boxOn!==false)layer(0,0,q,()=>{cBoxOp(()=>box(-v.w/2-6,-wh+10,v.w+12,2*wh-20,cRad(7),cFill('#b90824'),gold,1.65))},-.034)
     shadow(9,4);label(v.displayWord,0,m.b,q>.52?cTc(white):cAct(white),q>.52?1:6);shadow()
     if(q>.42)spark(v.w*.47,wh-13,13,q,theta)
    },0,1+.15*sin(k*PI))
   }
   stripe(stem,halfH+11,cap((sec-a.start)/(a.end-a.start)))
   shineCross(0,-halfH-27,61,'#ffebbc')
  }
  if(j===3){
   const isKmStr=km||/[\u1780-\u17FF\u1000-\u109F]/.test(a.text)
   let parts
   if(a.text.includes('\n')){
    parts=a.text.split(/\r?\n/).filter(Boolean)
    if(parts.length>2)parts=[parts.slice(0,Math.ceil(parts.length/2)).join('\n'),parts.slice(Math.ceil(parts.length/2)).join('\n')]
   }else{
    let l=adventSplitWords(a.text,isKmStr),h0=Math.ceil(l.length/2)
    parts=l.length>1?[adventJoinTokens(l.slice(0,h0),isKmStr),adventJoinTokens(l.slice(h0),isKmStr)]:l
   }
   let pms=parts.map((pt,k)=>fit(pt,k?99:84,534,{maxLines:2}))
   let gap=parts.length>1?max(58*(ov.lh||1),(pms[0].totalH+pms[1].totalH)*.28+18):0
   for(let k=0;k<parts.length;k++){
    let v=out((age-k*.076)/.411),s=k?1:-1,y=parts.length>1?s*gap:0
    layer(s*169*(1-v),y,v,()=>{
     let pm=fit(parts[k],k?99:84,534,{maxLines:2});optBox(0,0,pm.w,pm.totalH||pm.h)
     shadow(11,6);label(pm.text,0,pm.b,k?cAct('#ffdc74'):cTc(white),8);shadow()
    },s*(1-v)*.142)
   }
   if(parts.length>1)lens(0,0,182*t,'#ffb932',.88)
   else stripe(w,halfH+9,cap(age/1.16))
  }
  if(j===4){
   let u=out(age/.93)
   optBox(0,0,m.w,m.totalH||m.h)
   shadow(14,7);label(m.text,0,m.b,cTc('#ffe3ad'),8);shadow()
   layer(0,0,1,()=>{clip(-w,-halfH,2*u*w,halfH*2);label(m.text,0,m.b,cAct(white),-1)})
   let x=w*(2*u-1),y=halfH-9*sin(PI*u)
   arch([[-w,halfH],[mix(-w,x,.5),halfH-18*u,x,y]],gold,4)
   shineCross(x,y-24,53,gold);lens(x,y,61+37*(1-u),gold)
   for(let i=0;i<24;i++){let p=mod(age+rand(i),1);spark(x-p*51,y+34*p*sin(i),6*(1-p),1-u**5)}
  }
  if(j===5){
   let v=out(age/.29),g=gradient(0,-halfH,0,halfH,'#fffce2','#f9e4ab','#d09636')
   layer(0,0,1,()=>{
    let pts=[[-w,-halfH+21],[-w+21,-halfH],[w-21,-halfH],[w,-halfH+21],[w,halfH-21],[w-21,halfH],[-w+21,halfH],[-w,halfH-21]]
    if(ov.boxOn!==false)cBoxOp(()=>{
     shadow(13,6);poly(pts,cFill(g),'#fff6bb',3);shadow();layer(0,0,1,()=>poly(pts,null,'#872720',2),0,.967,.89)
    })
    label(m.text,0,m.b,cTc('#670f1b'))
    dot(0,-halfH,31,ov.hc||'#7c0a1c');circ(0,-halfH,30,ov.hc||gold,3);shineCross(0,-halfH-5,36,ov.hc||'#ffe783')
   },(v-1)*.168,1.33-.33*v+.035*sin(v*PI))
   let p=cap(age/.613);layer(0,0,1-p,()=>{c.scale(1,.37);circ(0,0,w*(.28+out(p)),gold,3)})
  }
 })
}
function scrollX(j){
 const g=(km?154:135)*(ov.lh||1),yellow='#ffdc72'
 let list=[]
 for(let k=-2;k<7;k++)if(abs(k-roll)<2.14)list.push(k)
 if(j===6){
  for(let s of [-1,1]){let y=s*g*.538;line([[-265,y],[265,y]],'#ffd475',2);lens(245*sin(theta*2)*s,y,113,'#ffac20')}
  glow(0,0,303,'#ff8f132c')
 }
 if(j===9){
  if(ov.boxOn!==false)for(let s of [-1,1])layer(0,0,1,()=>{
   cBoxOp(()=>{
    let m=gradient(0,0,272,0,'#b5884b','#fcdea1','#fff8da','#efd5a1')
    poly([[0,-206],[63,-225],[232,-225],[279,-211],[279,215],[163,201],[0,221]],cFill(m),'#e4b764',4)
    arch([[0,207],[110,174,273,205]],'#a67735',2)
   })
  },0,s,1)
  shineCross(0,-234,82);lens(0,-199,90,gold)
 }
 if(j===10){
  for(let s of [-1,1])arch([[s*279,-239],[s*370,0,s*279,239]],gold,2)
 }
 if(j===11){
  for(let s of [-1,1])layer(s*268,0,1,()=>{rect(-3,-219,6,438,gradient(0,-219,0,219,'#fff30000','#ffd561','#fff30000'));shineCross(0,0,59,gold)})
 }
 for(let k of list.sort((a,b)=>abs(b-roll)-abs(a-roll))){
  let d=k-roll,b=abs(d),f=smooth(1-b),a=rows[mod(k,4)],s=k%2?-1:1,u=1-f
  let y=d*g,x=0,angle=0,scale=.79+.21*f,opacity=smooth((2.03-b)/.93)*(.534+.466*f)
  if(j===7){y=d*g*.98-25*b;x=37*d;scale=1-d*.071-.16*u;angle=.033*d}
  if(j===8){y=d*g*.98;x=s*67*u;angle=-.038}
  if(j===9){y=d*123*(ov.lh||1);opacity=smooth((1.56-b)/.516)*(.59+.41*f);scale=.82+.18*f}
  if(j===10){x=sin(d*1.57)*49;y=sin(d*.764)*g*1.55;angle=d*.068}
  if(j===11){x=s*u*29;y=d*g*.91}
  layer(x,y,opacity,()=>{
   let m=fit(a.text,69,j===11?462:j===9?465:504,{maxH:g*.92}),h=g*.444,w=m.w/2+23
   if(j===6){
    optBox(0,0,m.w,m.totalH||m.h)
    shadow(12,6);label(m.text,0,m.b,cTc(white),8);shadow()
    layer(0,0,f,()=>karaoke(a,0,m,cTc(yellow),cAct('#fff5d8')))
   }
   if(j===7){
    let r=277
    if(ov.boxOn!==false)cBoxOp(()=>{
     poly([[-r,h-8],[r,h-8],[r-8,h+8],[-r+8,h+8]],'#0f254c')
     poly([[-r+16,-h],[r-16,-h],[r,h],[-r,h]],cFill(gradient(0,-h,0,h,'#103453ee','#0c1831ef','#1a5382e8')),'#8dcfff',2)
    })
    label(m.text,0,m.b,f>.5&&ov.hc?ov.hc:cTc(white))
    if(f>.1)lens(0,h,227,'#72eeff',f)
   }
   if(j===8){
    if(ov.boxOn!==false)cBoxOp(()=>box(-w,-h,w*2,h*2,cRad(6),cFill('#fff4d6')))
    label(m.text,0,m.b,cTc('#3a1813'))
    layer(0,0,1,()=>{clip(-w,-h,w*2*f,h*2);if(ov.boxOn!==false)box(-w,-h,w*2,h*2,cRad(6),ov.hc&&!ov.bc?ov.hc:cFill('#bb0c26'),gold,4);label(m.text,0,m.b,cAct(white))})
    if(f>.66)shineCross(-w+4,-h+6,47)
   }
   if(j===9){
    if(ov.boxOn!==false)cBoxOp(()=>box(-w,-h+7,2*w,2*h-14,cRad(2),cFill('#f9e9c3f0')))
    label(m.text,0,m.b,cTc('#412015'))
    layer(0,0,f,()=>{label(m.text,0,m.b,cAct('#a30d20'));line([[-w+20,h-13],[w-20,h-13]],'#b17e40',1.6)})
   }
   if(j===10){
    optBox(0,0,m.w,m.totalH||m.h)
    shadow(9,6);label(m.text,0,m.b,cTc(white),9);shadow()
    layer(0,0,f,()=>{label(m.text,0,m.b,ov.hc||ov.tc||ribbonGold(m.h));for(let z of [-1,1])spark(z*(w+10),0,19,1,theta)})
    for(let z of [-1,1])dot(-x+z*(314-abs(y)*.146),0,6,gold)
   }
   if(j===11){
    if(ov.boxOn!==false)cBoxOp(()=>box(-w,-h,w*2,h*2,cRad(8),cFill('#120e17b5')))
    let v=f*.5,len=v*w*2
    if(ov.boxOn!==false)for(let z of [-1,1])layer(0,0,f,()=>{rect(-w,-h,len,h*2,ov.hc||gradient(-w,0,0,0,'#e69922','#ffdf74'))},0,z,1)
    label(m.text,0,m.b,cTc(white))
    if(len>.5)layer(0,0,f,()=>{
     c.beginPath()
     if(f>=.999){c.rect(-w-4,-h-4,w*2+8,h*2+8)}
     else{c.rect(-w-4,-h-4,len+4,h*2+8);c.rect(w-len,-h-4,len+4,h*2+8)}
     c.clip()
     label(m.text,0,m.b,ov.hc?'#141414':(ov.tc&&!ov.hc?ov.tc:'#31130b'))
    })
   }
  },angle,scale,scale*(j===7?.79+.21*f:1))
 }
}

async function prepare(){
 const [n,h,z]=await Promise.all(['noel.png','holy.png','crest.png'].map(image));crest=z
 const coords=[[6,18,425,405],[433,22,826,410],[849,5,1243,414],[0,435,418,831],[439,429,811,826],[864,416,1229,835],[4,841,411,1242],[415,864,829,1211],[831,912,1254,1203],[6,48,426,391],[472,1,780,418],[838,22,1247,406],[15,425,402,823],[409,491,839,795],[913,422,1171,821],[9,830,403,1245],[411,829,842,1231],[846,836,1254,1249]]
 sprites=coords.map(([x,y,a,b],i)=>{let im=create(a-x,b-y);im.getContext('2d').drawImage(i<9?n:h,-x,-y);return im})
}
function render(canvas,time,opt={}){
 c=canvas.getContext('2d')
 const {lang='vi',font=0,sub=20,edge=6,fx=6,background=true,scale=1,y=682,cues=(sub>=20?prayers:lyrics)[lang],duration=8,adj=currentAdj}=opt
 ov=adj||{}
 cycle=duration;sec=mod(time,duration);clock=sec*8/duration;theta=T*clock/8
 rows=cues;face=currentFont;km=(lang==='km'||lang==='my')
 if(!opt.cues&&sec<rows[0].start-.22)sec+=duration
 idx=0;for(let i=0;i<rows.length;i++)if(sec>=rows[i].start-cueLead(i))idx=i
 roll=0
 for(let i=1;i<=4;i++){
  let t=i===4?duration+rows[0].start:rows[i].start
  roll+=smooth((sec-t+.552)/.61)
 }
 if(idx===0)roll-=1-smooth((sec-rows[0].start+.552)/.61)
 beat=exp(-mod(clock-.27,2)*4.1)
 c.save();c.setTransform(canvas.width/720,0,0,canvas.height/1280,0,0)
 c.clearRect(0,0,720,1280);c.textAlign='center';c.lineJoin='round';c.lineCap='round'
 if(background){c.drawImage(stage,0,0,720,1280);rect(0,0,720,1280,gradient(0,0,0,1280,'#04102425','#05102538','#0b020fbd','#14041097','#0e030513'))}
 beat=rows.reduce((sum,z)=>max(sum,exp(-mod(sec-z.start+.076,cycle)*5.1)),0)
 
 
 if(sub>=0)layer(360,y,1,()=>sub>=20?crossWords(sub):sub<10?phrase(sub):marquee(sub),0,scale)
 if('letterSpacing' in c)c.letterSpacing='0px'
 c.restore()
}
return {groupId,localId,subAt,titles,combos,faces,toName,code,prepare,render}
})()

const Ring=(()=>{'use strict';
const W=1080,H=1920,TAU=2*Math.PI,{sin,cos,abs,pow,PI}=Math;
const sat=x=>Math.max(0,Math.min(1,x)),ease=x=>sat(x)**3*(10-15*sat(x)+6*sat(x)**2),out=x=>1-(1-sat(x))**4,rand=k=>((sin(k*491.312+1)*41352.27)%1+1)%1;
const faces={vi:['BeVietnamPro-Bold','Lora-Bold','Montserrat-Bold'],km:['Battambang-Bold','Suwannaphum-Bold','KantumruyPro_wght'],my:['Noto Sans Myanmar UI ExtraBold','Noto Serif Myanmar Bold','Masterpiece Uni Round']};
let frames=[],bg,ctx,lang,km,font,fps=30,rows,style,rv={lh:1,ls:0,wrapScale:1,bold:true,italic:false,tc:null,hc:null,sc:null,sw:null,strokeOn:null,bc:null,bo:null,br:null,boxOn:null};
const rTc=d=>rv.tc||d,rHc=d=>rv.hc||d,rAct=d=>rv.hc||rv.tc||d,rRad=d=>rv.br!=null?rv.br:d,rFill=d=>rv.bc||d
const rBoxOp=fn=>{if(rv.boxOn===false)return;if(rv.bo!=null)wrap(0,0,rv.bo/100,fn);else fn()}
function rOptBox(cx,cy,mw,mh,r=16){
 if(rv.boxOn!==true)return
 const px=34,py=18*(.6+.4*(rv.lh||1))
 ctx.save();ctx.beginPath();ctx.roundRect(cx-mw/2-px,cy-mh/2-py,mw+px*2,mh+py*2,rRad(r))
 ctx.fillStyle=hexRgba(rv.bc||'#181818',(rv.bo!=null?rv.bo:85)/100);ctx.fill();ctx.restore()
}
async function prepare(){
 for(let i=0;i<120;i+=(host?4:10))await Promise.all(Array.from({length:host?4:10},async(_,j)=>{frames[i+j]=await image('b/'+String(i+j).padStart(3,'0')+'.webp')}))
}
function pen(c,w){ctx.strokeStyle=c;ctx.lineWidth=w;ctx.stroke()}
function line(pts,c,w){ctx.beginPath();pts.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));pen(c,w)}
function fill(c){ctx.fillStyle=c;ctx.fill()}
function grad(x,y,a,b,...cols){let g=ctx.createLinearGradient(x,y,a,b);cols.forEach((c,i)=>g.addColorStop(i/(cols.length-1),c));return g}
function wrap(x,y,alpha,fn){if(alpha<.001)return;ctx.save();ctx.translate(x,y);ctx.globalAlpha*=sat(alpha);fn();ctx.restore()}
function glow(x,y,r,color){let g=ctx.createRadialGradient(x,y,0,x,y,r);g.addColorStop(0,color);g.addColorStop(1,'rgba(255,146,33,0)');ctx.fillStyle=g;ctx.fillRect(x-r,y-r,r*2,r*2)}
function spark(x,y,r,a,spin=0){
 if(a<.003)return
 wrap(x,y,a,()=>{glow(0,0,r*2,'#ffad36cc');ctx.rotate(spin);ctx.beginPath()
 for(let j=0;j<8;j++){let d=(j%2?.152:1)*r;ctx.lineTo(d*cos(PI*j/4)*.8,d*sin(PI*j/4))}
 fill('#fffbdc')})
}
function shadow(b=0,y=0,c='#190204a8'){ctx.shadowColor=c;ctx.shadowBlur=b*ctx.canvas.width/W;ctx.shadowOffsetY=y*ctx.canvas.width/W}
function fest(t){
 let u=t*TAU/8;
 wrap(540,459,1,()=>{glow(0,-36,492,'#fcac4433');for(let i=0;i<12;i++){
 ctx.rotate(PI/6);ctx.beginPath();ctx.moveTo(-16,0);ctx.lineTo(-53,-416);ctx.lineTo(53,-416);ctx.lineTo(16,0);fill(grad(0,0,0,-416,'#ffc36a18','#ffbb4800'))}})
 for(let i=0;i<118;i++){
 let z=rand(i+7),x=rand(i)*W+42*sin(u*(1+i%3)+i),y=((rand(i+181)+t*(1+i%2)/8)%1)*H;
 let a=(.52+.4*sin(u*3+i))*(y>762&&y<1400?.22:.82);
 wrap(x,y,a,()=>{let r=1+4.8*z**3;ctx.beginPath();ctx.arc(0,0,r,0,TAU);fill(i%3?'#fffbdf':'#ffbc5e');if(z>.78)glow(0,0,5*r,'#ffdf9b64')})
 }
 for(let [time,s,p] of hits){
  let age=(t-time+4)%4;if(age>1.56)continue
  let x=540+s*215,y=565;
  wrap(x,y,(1-age/1.56)**2,()=>{
   ctx.globalCompositeOperation='lighter'
   for(let i=0;i<26;i++){
    let d=rand(i*78+time),a=d*3.4-.43,r=(48+rand(i+time)*344)*out(age/1.85);
    spark(s*(r*cos(a)+age*44),r*sin(a)+age*age*132,(3+9*rand(i+19)),.66+.34*cos(age*11+i),age+i)
   }
  })
 }
 let im=frames[Math.floor(t*30+1e-5)%120];
 ctx.drawImage(im,145,127,790,632);
 for(let [time,s] of hits){
  let age=(t-time+4)%4;
  if(age<.39){spark(540+s*(248+sin(age*11)*44),535+sin(age*10)*28,38*sin(PI*age/.39),.95,age*3)}
 }
}
function setup(text,max=854,size=110,opts={}){
 const s=String(text??''),isKm=km||/[\u1780-\u17FF\u1000-\u109F]/.test(s)
 const safeScale=Math.max(1,rv.scale||1),dxPad=Math.min(144,abs(rv.dx||0)*10.8)
 const effMax=Math.min(max*(rv.wrapScale||1),Math.max(360,(940-2*dxPad-(opts.rotMargin||0))/safeScale))
 const effLs=isKm?0:(rv.ls||0)
 if('letterSpacing' in ctx)ctx.letterSpacing=effLs?effLs+'px':'0px'
 const wt=(rv.italic?'italic ':'')+(rv.bold===false?'400 ':'700 ')
 const set=h=>{ctx.font=wt+h+'px "'+font+'", sans-serif'}
 const meas=(txt,h)=>{set(h);return ctx.measureText(txt).width}
 const res=adventWrapText(meas,s,effMax,size,{
  isKm,maxLines:opts.maxLines||3,maxH:opts.maxH||0,
  singleLine:!!opts.singleLine,singleTolerance:opts.singleTolerance||1.22,
  lineRatio:isKm?1.48:1.18,lhScale:rv.lh||1
 })
 set(res.h)
 const m=ctx.measureText(res.lines[0])
 return {w:res.mw,h:res.h,base:(m.actualBoundingBoxAscent-m.actualBoundingBoxDescent)*.5,lines:res.lines,step:res.step,totalH:res.totalH,text:res.text}
}
function label(str,x,y,color,stroke=0){
 const effS=stroke===-1?0:(rv.strokeOn===false?0:(rv.strokeOn===true?(rv.sw!=null?rv.sw:(stroke>0?stroke:6)):stroke))
 const effSc=rv.sc||'#210b12'
 const s=String(str??'')
 if(s.includes('\n')){
  const lines=s.split(/\r?\n/),fs=parseFloat((ctx.font.match(/(\d+(?:\.\d+)?)px/)||[])[1]||90),isKm=km||/[\u1780-\u17FF\u1000-\u109F]/.test(s),step=fs*(isKm?1.48:1.18)*(rv.lh||1),y0=y-((lines.length-1)/2)*step
  for(let li=0;li<lines.length;li++){
   if(effS>0){ctx.lineWidth=effS;ctx.strokeStyle=effSc;ctx.strokeText(lines[li],x,y0+li*step)}
   ctx.fillStyle=color;ctx.fillText(lines[li],x,y0+li*step)
  }
  return
 }
 ctx.fillStyle=color
 if(effS>0){ctx.lineWidth=effS;ctx.strokeStyle=effSc;ctx.strokeText(s,x,y)}
 ctx.fillText(s,x,y)
}
function cueAt(t){
 let k=-1;for(let i=0;i<rows.length;i++)if(t>=rows[i].start-.34)k=i;return k
}
function ribbon(t){
 for(let i=0;i<rows.length;i++){
  let c=rows[i],age=t-c.start+.4,exit=(rows[i+1]?.start??8.13)-t-.07;
  if(age<=0||exit<=0)continue
  let open=out(age/.48)*ease(exit/.39),v=out(age/.47),dir=i%2?1:-1
  wrap(540,1037+(1-v)*64-(1-ease(exit/.34))*81,ease(age/.12)*ease(exit/.27),()=>{
   let m=setup(c.text,779,km?108:111),{w,h,base}=m,a=(w+108)/2,baseB=(km?128:107)*(.6+.4*(rv.lh||1)),b=m.lines.length>1?Math.max(baseB,(m.totalH||m.h)/2+28):baseB
   ctx.rotate(dir*(.025+.065*(1-v))+.007*sin(t*PI))
   if(rv.boxOn!==false)for(let s of [-1,1])wrap(0,0,ease(age/.3),()=>{
    rBoxOp(()=>{
     ctx.scale(s,1);let stretch=out((age-.08)/.46)
     let x=a*open-28,j=x+126*stretch
     ctx.beginPath();ctx.moveTo(x,-b+52);ctx.lineTo(j,-b+33);ctx.lineTo(j-43*stretch,28);ctx.lineTo(j,b+33);ctx.lineTo(x,b+39);ctx.closePath()
     fill(rFill(grad(x,0,j,0,'#440014','#b50623','#670016')));pen('#f8c367',3)
     ctx.beginPath();ctx.moveTo(x,b+39);ctx.lineTo(x+27,b-5);ctx.lineTo(x-10,b-7);fill('#3d000e')
    })
   })
   if(rv.boxOn!==false)wrap(0,0,1,()=>{
    rBoxOp(()=>{
     ctx.scale(Math.max(.001,open),1)
     ctx.beginPath();ctx.roundRect(-a,-b,a*2,b*2,rRad(20))
     shadow(26,17);fill(rFill(grad(0,-b,0,b,'#e42231','#a50520','#830216','#b30a1f','#640015')));shadow();pen('#ffcf82',4)
     ctx.clip()
     fill(grad(-a,0,a,0,'#49001599','#ff1f210e','#fe737525','#ffffff00','#43001277'))
     for(let s of [-1,1])line([[-a+18,(b-14)*s],[a-18,(b-14)*s]],'#ffcf7c',2)
     let shift=(age*1.25-.6)*2*a
     ctx.fillStyle=grad(shift-150,0,shift+140,0,'#ffecbe00','#ffcf872e','#ffeab700');ctx.fillRect(-a,-b,2*a,2*b)
    })
   })
   ctx.beginPath();ctx.rect(-a*open,-b-40,2*a*open,2*b+80);ctx.clip()
   shadow(7,6);label(m.text,0,base+23*(1-out((age-.07)/.4)),rTc('#fff6dc'),0)
   shadow()
   const mapped=adventMapWordsToLines(txt=>ctx.measureText(txt).width,c.words,m.lines,m.step)
   for(let z of mapped.words){
    let q=t-z.start
    if(q<-.12)break
    let lineText=m.lines[z.li],lineH=m.lines.length===1?b*2+80:Math.max(m.h*1.8,m.step+24)
    wrap(z.xLeft,z.yOff,ease((q+.12)/.18),()=>{ctx.beginPath();ctx.rect(-4,-lineH/2,z.w*ease((q+.12)/(km?.75:.29))+8,lineH);ctx.clip();label(lineText,-z.xLeft,base,rHc(grad(0,-h/2,0,h/2,'#fffee9','#ffe69a','#ffce62')),-1)})
   }
  })
 }
}
function couplet(t){
 for(let i=0;i<4;i+=2){
 let cs=rows.slice(i,i+2),age=t-cs[0].start+.38,exit=(i?8:rows[2]?.start??8)-t-.04
 if(age<0||exit<0)continue
 wrap(540,1042-86*(1-ease(exit/.4)),ease(exit/.36),()=>{
  const ms=cs.map((c,j)=>setup(c.text,877,(j?140:104)-(km?12:0),{maxLines:2}))
  const h0=ms[0].totalH||ms[0].h,h1=ms[1]?(ms[1].totalH||ms[1].h):0
  const multi=ms[0].lines.length>1||(ms[1]&&ms[1].lines.length>1)
  const baseGap=166*(rv.lh||1),extra=multi?Math.max(0,(h0+h1)*.56+34-baseGap):0
  const zs=[-76*(rv.lh||1)-extra*.45,90*(rv.lh||1)+extra*.55]
  cs.forEach((c,j)=>{
   let start=t-c.start+.29,pr=out(start/.5),m=setup(c.text,877,(j?140:104)-(km?12:0),{maxLines:2}),z=zs[j]
   wrap(0,z+(1-pr)*57,ease(start/.3),()=>{
    rOptBox(0,0,m.w,m.totalH||m.h)
    if(km){
     const ch=Math.max(260,(m.totalH||m.h)+80)
     ctx.beginPath();ctx.rect(-m.w/2-20,-ch/2,(m.w+40)*pr,ch);ctx.clip()
    }
    const mapped=adventMapWordsToLines(txt=>ctx.measureText(txt).width,c.words,m.lines,m.step).words
    for(let w of mapped){
     let wordage=t-w.start+.27,d=out(wordage/.42)
     wrap(w.xCenter,w.yOff+33*(1-d),ease(wordage/.28),()=>{
      let k=1+.048*sin(d*PI);ctx.scale(k,k)
      let gold=grad(0,-m.h*.54,0,m.h*.48,'#ffffe4','#ffe690','#ffba44')
      shadow(16,8,'#0a000ae8');label(w.displayWord,0,m.base,j?rAct(gold):rTc('#fff9e8'),11);shadow()
     })
    }
   })
  })
  if(cs[1]){
   let q=out((t-cs[1].start+.12)/1.05),d=ms[1].w*.54,yShift=extra*.55+(ms[1].lines.length>1?Math.max(0,(h1-ms[1].h)*.5):0);
   let x=v=>d*(2*v-1),y=v=>(222-27*sin(PI*v)-16*v)*(.5+.5*(rv.lh||1))+yShift
   if(q>0){
    for(let i=1;i<=80*q;i++)line([[x((i-1)/80),y((i-1)/80)],[x(i/80),y(i/80)]],'#ffd869',1+7*sin(PI*i/80))
    spark(x(q),y(q),23,.95-q**12*.86,q*2)
   }
  }
 })
 }
}
function snow(w,b){
 ctx.beginPath();ctx.moveTo(-w+13,-b+17)
 for(let i=-w+12;i<=w-12;i+=3)ctx.lineTo(i,-b+2+sin(i*.087)*1.8+sin(i*.021)*3.5)
 for(let i=w-11;i>=-w+12;i-=3)ctx.lineTo(i,-b+14+sin(i*.046)*3.6+sin(i*.111)*1.8+13*pow(Math.max(0,sin(i*.039)),17))
 fill(grad(0,-b,0,-b+31,'#fff','#fff','#bcd4e7'))
}
function rolling(t,ice){
 let p=0
 for(let i=1;i<4;i++)p+=ease((t-rows[i].start+.55)/.63)
 p+=ease((t-7.42)/.58)
 if(t<.49)p-=1-ease((t+.58)/1.07)
 let fade=ease((8-t)/.52)*ease(t/.35),step=(km?222:190)*(rv.lh||1),activeHalf=0
 for(let i=0;i<4;i++){
  let c=rows[i],d=i-p,f=ease(1-abs(d)),s=.84+.16*f,a=(.56+.44*f)*ease((1.83-abs(d))/.99)
  if(a<.001)continue
  wrap(540,1062+d*step,fade*a,()=>{
   ctx.scale(s,s)
   let m=setup(c.text,821,km?99:100,{maxH:step*.9}),{w,h,base}=m,a=w/2+57,baseB=(km?103:87)*(.6+.4*(rv.lh||1)),b=m.lines.length>1?Math.max(baseB,(m.totalH||h)/2+24):baseB;
   if(abs(d)<.6)activeHalf=Math.max(activeHalf,b+12)
   if(ice){
    if(rv.boxOn!==false)rBoxOp(()=>{
     ctx.beginPath();ctx.roundRect(-a,-b,2*a,2*b,rRad(29));shadow(25,14)
     fill(rFill(grad(0,-b,0,b,'#f94237','#c51023','#8f0611','#610413','#ce211c')));shadow();pen('#ffcc8c',3.5)
     ctx.beginPath();ctx.roundRect(-a+9,-b+8,2*a-18,2*b-17,Math.max(1,rRad(29)-6));pen('#ffcca782',2)
     snow(a,b)
    })
    shadow(7,5);label(m.text,0,base+5,f>.5&&rv.hc?rv.hc:rTc('#fffcee'),6);shadow()
   }else{
    rOptBox(0,0,w,m.totalH||h)
    shadow(17,7,'#000b');label(m.text,0,base,rTc('#fffbf2'),12);shadow()
    wrap(0,0,f,()=>{
     let lit=km?ease((t-c.start+.12)/.7):sat((t-c.start+.09)/(c.end-c.start))
     ctx.beginPath();ctx.rect(-a,-b,2*a*lit,b*2);ctx.clip()
     label(m.text,0,base,rAct(grad(0,-h/2,0,h/2,'#fff7c9','#ffdc65','#ffb733')),-1)
    })
   }
  })
 }
 if(!ice)for(let s of [-1,1])wrap(540,1062+s*Math.max((km?120:96)*(rv.lh||1),activeHalf),fade,()=>{
   let g=grad(-414,0,414,0,'#fcbe4900','#ffce7b','#fff1c4','#ffce7b','#fcbe4900')
   line([[-414,0],[414,0]],g,2.4);spark(365*sin(PI*t/2+s),0,14,.9,t*1.1)
 })
}
function draw(canvas,t,which=0,locale='vi',type=0,transparent=false,adj=currentAdj){
 t=(t+8)%8;style=which;lang=locale;km=lang==='km';font=currentFont;rows=custom||lyrics[lang];ctx=canvas.getContext('2d');rv=adj||{}
 ctx.save();ctx.setTransform(canvas.width/W,0,0,canvas.height/H,0,0);ctx.textAlign='center';ctx.lineJoin='round';ctx.lineCap='round';ctx.clearRect(0,0,W,H)
 try{
  if(!transparent){
   ctx.drawImage(bg,0,0,W,H);ctx.fillStyle=grad(0,0,0,H,'#04112526','#0c0b2742','#0c060fbe','#0d070c78','#1e080841');ctx.fillRect(0,0,W,H)
  }
  fest(t)
  if(style===0)ribbon(t);else if(style===1)couplet(t);else rolling(t,style===2);
 }finally{
  if('letterSpacing' in ctx)ctx.letterSpacing='0px'
  ctx.restore()
 }
}

return {prepare,draw}})()
const Ten=(()=>{
const PI=Math.PI,T=PI*2,{sin,cos,pow,abs,min,max,floor,ceil}=Math
const E=x=>min(1,max(x,0)),smooth=x=>(x=E(x),x*x*(3-2*x)),out=x=>1-(1-E(x))**4
const rand=n=>{let x=sin(n*324.129+53)*352.49;return x-floor(x)}
const gold='#ffdc85',cream='#fff5de',navy='#122241',ink='#321721'
const TS=540/1080
let c,t,q,k,u,L,a,A,I,phase,prev,back,tv={lh:1,ls:0,wrapScale:1,bold:true,italic:false,tc:null,hc:null,sc:null,sw:null,strokeOn:null,bc:null,bo:null,br:null,boxOn:null}
const tTc=d=>tv.tc||d,tHc=d=>tv.hc||d,tAct=d=>tv.hc||tv.tc||d,tRad=d=>tv.br!=null?tv.br*TS:d,tFill=d=>tv.bc||d
const tBoxOp=fn=>{if(tv.boxOn===false)return;if(tv.bo!=null)fade(tv.bo/100,fn);else fn()}
function tOptBox(x,y,text,sz,f,limit=444,padX=16,padY=9,opts={}){
 if(tv.boxOn!==true)return
 const s=String(text??'').trim()
 if(!s)return
 const m=tFit(s,sz,f,limit,opts),bh=(m.totalH||m.h)*1.24+padY*2*(.6+.4*(tv.lh||1)),bw=m.w+padX*2
 box(x-bw/2,y-bh/2,bw,bh,hexRgba(tv.bc||'#181818',(tv.bo!=null?tv.bo:85)/100),tRad(14*TS))
}
function at(x,y,z,rot,fn,al=1){c.save();c.translate(x,y);c.scale(z,z);c.rotate(rot);c.globalAlpha*=E(al);fn();c.restore()}
function fade(f,fn){at(0,0,1,0,fn,f)}
function grad(x,y,b,d,...cols){let g=c.createLinearGradient(x,y,b,d);cols.forEach((v,i)=>g.addColorStop(i/(cols.length-1),v));return g}
const vert=(y,h,...cl)=>grad(0,y,0,y+h,...cl)
function box(x,y,w,h,col,r=0){c.beginPath();c.roundRect(x,y,w,h,r);c.fillStyle=col;c.fill()}
function dot(x,y,r,f,h=r){c.beginPath();c.ellipse(x,y,r,h,0,0,T);c.fillStyle=f;c.fill()}
function glow(x,y,r,f){let g=c.createRadialGradient(x,y,0,x,y,r);g.addColorStop(0,f);g.addColorStop(1,f.slice(0,7)+'00');dot(x,y,r,g)}
function path(d,f,s,w=1){let g=new Path2D(d);if(f){c.fillStyle=f;c.fill(g)}if(s){c.lineWidth=w;c.strokeStyle=s;c.stroke(g)}}
function arc(x,y,r,s,w=1,b=0,e=T){c.beginPath();c.arc(x,y,r,b,e);c.lineWidth=w;c.strokeStyle=s;c.stroke()}
function line(x,y,b,d,s,w=1){c.beginPath();c.moveTo(x,y);c.lineTo(b,d);c.strokeStyle=s;c.lineWidth=w;c.stroke()}
function tSetFont(sz,f,s=''){
 const isKm=(language==='km'||language==='my')||/[\u1780-\u17FF\u1000-\u109F]/.test(String(s||''))
 const effLs=isKm?0:(tv.ls||0)*TS
 if('letterSpacing' in c)c.letterSpacing=effLs?effLs+'px':'0px'
 const wt=(tv.italic?'italic ':'')+(tv.bold===false?'400 ':'700 ')
 c.font=wt+sz+'px "'+currentFont+'"'+(f==='serif'?', serif':', sans-serif')
}
function measure(v,sz,f){
 const s=String(v??'')
 tSetFont(sz,f,s)
 if(s.includes('\n')){let mw=0;for(const ln of s.split(/\r?\n/))mw=max(mw,c.measureText(ln).width);return mw}
 return c.measureText(s).width
}
function tFit(v,sz,f,limit=444,opts={}){
 const s=String(v??''),isKm=language==='km'||/[\u1780-\u17FF\u1000-\u109F]/.test(s)
 const safeScale=max(1,tv.scale||1),dxPad=min(72,abs(tv.dx||0)*5.4),rotPad=opts.rotMargin||0
 const effLim=opts.ignoreSafeClamp?limit:min(limit*(tv.wrapScale||1),max(180,(468-2*dxPad-rotPad)/safeScale))
 const meas=(txt,h)=>{tSetFont(h,f,txt);return c.measureText(txt).width}
 const res=adventWrapText(meas,s,effLim,sz,{
  isKm,maxLines:opts.maxLines||3,maxH:opts.maxH||0,
  singleLine:!!opts.singleLine,singleTolerance:opts.singleTolerance||1.22,
  lineRatio:isKm?1.48:1.18,lhScale:tv.lh||1
 })
 tSetFont(res.h,f,s)
 return {...res,w:res.mw}
}
function label(v,x,y,sz,f,col,limit=444,shadow=true,stroke=0,sc=navy,opts={}){
 const effS=stroke===-1?0:(tv.strokeOn===false?0:(tv.strokeOn===true?(tv.sw!=null?tv.sw*TS:(stroke>0?stroke:5*TS)):stroke))
 const effSc=tv.sc||sc
 const s=String(v??'')
 c.save();const res=tFit(s,sz,f,limit,opts);sz=res.h;c.textAlign='center';c.textBaseline='alphabetic'
 if(shadow){c.shadowColor='#080714bc';c.shadowBlur=6;c.shadowOffsetY=3}
 if(res.lines.length>1){
  const lines=res.lines,step=res.step,y0=y-((lines.length-1)/2)*step
  for(let li=0;li<lines.length;li++){
   const m=c.measureText(lines[li]),base=y0+li*step+(m.actualBoundingBoxAscent-m.actualBoundingBoxDescent)/2
   if(effS>0){c.strokeStyle=effSc;c.lineWidth=effS;c.strokeText(lines[li],x,base)}
   c.fillStyle=col;if(effS>0)c.shadowColor='transparent';c.fillText(lines[li],x,base)
  }
  c.restore();return
 }
 let m=c.measureText(res.lines[0]),base=y+(m.actualBoundingBoxAscent-m.actualBoundingBoxDescent)/2
 if(effS>0){c.strokeStyle=effSc;c.lineWidth=effS;c.strokeText(res.lines[0],x,base);c.shadowColor='transparent'}
 c.fillStyle=col;c.fillText(res.lines[0],x,base);c.restore()
}
function star(x,y,r,col=cream,num=4,spin=0){at(x,y,r,spin,()=>{c.fillStyle=col;c.beginPath();for(let i=0;i<num*2;i++){let b=i*PI/num;c.lineTo(sin(b)*(i%2?.24:1),cos(b)*(i%2?.24:1))}c.closePath();c.fill()})}
function glint(x,y,r){glow(x,y,r*2,'#ffba478a');star(x,y,r,gold,4,.1);star(x,y,r*.65,'#ffffff')}
function cross(x,y,z,col=gold){at(x,y,z,0,()=>path('M-4 -32H4V-16H21V-8H4V35H-4V-8H-21V-16H-4Z',col))}
function sky(...v){box(0,0,540,960,vert(0,960,...v))}
function flecks(N,color,wind=0,ymax=960){for(let i=0;i<N;i++){let x=rand(i)*540+wind*sin(phase+7*i),y=(rand(i+26)*ymax-q*ymax+2*ymax)%ymax;fade((.62+.35*sin(phase*2+i))*min(1,y/60,(ymax-y)/60),()=>dot(x,y,.6+rand(i+87)*1.65,color))}}
function heavens(n=110){for(let i=0;i<n;i++){let x=rand(i)*540,y=rand(i+50)*610,m=.55+.4*sin(phase*2+i);fade(m,()=>i%11?dot(x,y,rand(i+132)*1.6+.4,cream):star(x,y,3+4*m))}}
function rays(x,y,count,r,h,col,spin=0){at(x,y,1,spin,()=>{for(let i=0;i<count;i++)at(0,0,1,T*i/count,()=>line(0,-r,0,-r-h*(i%3?.62:1),col,i%3?1:2))})}
function hills(y,v,f,seed){c.fillStyle=f;c.beginPath();c.moveTo(0,970);for(let x=-5;x<=555;x+=10)c.lineTo(x,y+v*(sin(x/93+seed)+.31*sin(x/36+seed)+.12*sin(x/14)));c.lineTo(550,970);c.fill()}
function town(){
 for(let j=0;j<3;j++){
 let color=['#354579','#202d58','#0a1633'][j];hills(680+j*78,28,color,j)
 for(let i=0;i<14;i++){let x=i*44-26,y=658+j*87+sin(x/99+j)*22-rand(i+27*j)*42,w=32+rand(i+77)*27
 box(x,y,w,90,color);if(i%3===0)dot(x+w/2,y,w/2,color);else path('M'+x+' '+y+'l'+w/2+' -13l'+w/2+' 13Z',color)
 box(x+5,y+10,6,12,gold,2);box(x+18,y+10,6,12,i%2?'#ed8743':gold,2);glow(x+8,y+16,25,'#ff962850')
 }}
 at(275,727,1,0,()=>{path('M-112 62V-28L-7 -100L106 -28V62Z',vert(-80,130,'#ffbf46','#ffefd4'));glow(0,-6,131,'#ffc845be')
 path('M-149 -12L-7 -113L141 -17L132 -6L101 -22V65H87V-32L-7 -94L-93 -31V68H-109V-22L-141 -1Z','#0d1633')
 path('M-83 68Q-58 -2 -49 -12Q-34 -21 -31 -9L-18 24L-4 26L-18 37L-6 65ZM34 65Q28 28 43 -13L38 -25L61 -29L66 -11L79 65Z M-21 21Q2 30 27 20L17 39H-11Z','#131838')
 dot(-38,-14,10,navy);dot(48,-21,13,navy);arc(3,15,13,cream,2);dot(3,17,6,cream);line(-8,39,16,60,navy,5);line(16,39,-8,60,navy,5);glow(3,14,43,'#fff79688')})
 hills(795,19,'#09142c',3);hills(862,17,'#050c22',1)
}
function trail(x,y,z){
 for(let i=0;i<3;i++){c.beginPath();c.moveTo(x-190,y-65-i*11);c.bezierCurveTo(x-104,y-5-i*9,x-70,y+14+i*5,x,y);c.lineWidth=i===1?2:1;c.strokeStyle=grad(x-180,y,x,y,'#ffd68300','#ffd683a0',cream);c.stroke()}
 glow(x,y,68,'#ffbc4085');at(x,y,z,0,()=>{star(0,0,26,gold,4,PI/4);c.scale(1,1.6);star(0,0,34,cream);star(0,0,15,'#ffffff')})
}
function words(s,y,f,sz,co,hot,mode){
 let res=tFit(s.text,sz,f,426,{maxLines:3}),mapped=adventMapWordsToLines(txt=>measure(txt,res.h,f),s.words,res.lines,res.step).words
 let idx=max(0,mapped.filter(w=>w.start<=t+.045).length-1),v=mapped[idx]||mapped[0]||{start:0,end:1,xCenter:0,yOff:0},move=smooth((t-v.start+.08)/.17),prevW=mapped[max(0,idx-1)]||v
 let xx=270+prevW.xCenter+(v.xCenter-prevW.xCenter)*move,yy=y+prevW.yOff+(v.yOff-prevW.yOff)*move
 mapped.forEach((w,j)=>{let active=j===idx,bump=active?sin(PI*E((t-w.start+.04)/.26)):0
 at(270+w.xCenter,y+w.yOff-bump*5,1+.045*bump,0,()=>label(w.displayWord,0,0,res.h,f,active?hot:co,500,true,mode===2?5:0,'#071811',{singleLine:true,ignoreSafeClamp:true}))})
 return [xx,yy]
}
function stable(){
 if(back){sky('#040d31','#213f83','#ef936e','#150d34');glow(366,206,228,'#4578de6a');heavens();town()}
 let x=270+136*sin(phase-1.5);trail(x,213+cos(phase)*43,1+.14*sin(phase*4))
 let j=k-k%2;let s=A[j],b=A[j+1]||A[j]
 let maxH0=185,maxH1=210
 let m0=tFit(s.text,63,'Lora',424,{maxLines:3,maxH:maxH0}),m1=b!==s?tFit(b.text,89,'Dance',437,{maxLines:3,maxH:maxH1,rotMargin:12}):m0
 let gap=max(90*(tv.lh||1),(m0.lines.length>1||(b!==s&&m1.lines.length>1))?(m0.totalH+m1.totalH)*.56+22:0)
 const topNeed=m0.totalH*.5,botNeed=b!==s?m1.totalH*.5+65:0
 if(topNeed+gap+botNeed>850){
  const sf=850/max(1,topNeed+gap+botNeed)
  maxH0=max(76,m0.totalH*sf);maxH1=max(84,m1.totalH*sf)
  m0=tFit(s.text,63,'Lora',424,{maxLines:3,maxH:maxH0})
  m1=b!==s?tFit(b.text,89,'Dance',437,{maxLines:3,maxH:maxH1,rotMargin:12}):m0
  gap=max(90*(tv.lh||1),(m0.lines.length>1||(b!==s&&m1.lines.length>1))?(m0.totalH+m1.totalH)*.56+22:0)
 }
 let syBase=412-(gap-90*(tv.lh||1))*.35
 if(syBase-m0.totalH*.5<50)syBase=50+m0.totalH*.5
 if(syBase+gap+(b!==s?m1.totalH*.5+65:0)>900)syBase=max(50+m0.totalH*.5,900-gap-(b!==s?m1.totalH*.5+65:0))
 let sy1=syBase+(1-out((t-s.start+.16)/.42))*24
 at(270,sy1,1,0,()=>{tOptBox(0,0,s.text,63,'Lora',424,16,9,{maxLines:3,maxH:maxH0});label(s.text,0,0,63,'Lora',tTc(cream),424,true,0,navy,{maxLines:3,maxH:maxH0})},k===j?1:.84)
 let m=out((t-b.start+.18)/.42)
 if(m&&b!==s){const uy=m1.lines.length>1?max(0,(m1.totalH-m1.h)*.5)+10:0;at(270,syBase+gap+24*(1-m),.88+.12*m,-.045,()=>{tOptBox(0,0,b.text,89,'Dance',437,16,9,{maxLines:3,maxH:maxH1,rotMargin:12});label(b.text,0,0,89,'Dance',tAct(gold),437,true,0,navy,{maxLines:3,maxH:maxH1,rotMargin:12});path('M-140 '+(50+uy)+'Q-42 '+(29+uy)+' 142 '+(39+uy)+'Q-61 '+(35+uy)+' -140 '+(53+uy)+'Z',gold);let s=E((t-b.start)/(b.end-b.start));glint(282*s-140,50+uy-11*sin(s*2.1),11);for(let j=1;j<8;j++)star(282*s-140-j*6,49+uy-11*sin(s*2.1)+5*sin(j+t*3),3-j*.35,gold)},m)}
}
function candle(x,y,z,i){
 at(x,y,z,0,()=>{let r=sin(phase*4+i);glow(0,-34,120+r*11,'#fe8d2d99');box(-27,0,54,330,grad(-27,0,27,0,'#8e4325','#ffc572','#ffe3a5','#ce7a36','#773124'),7);dot(0,4,27,'#fff1bf',7);path('M-27 3 Q-24 53 -20 33 T-13 57 Q-10 72 -8 10Z','#ffdda0');line(0,2,0,-14,ink,3)
 at(0,-9,1+.07*r,r*.09,()=>{path('M0 0Q-22 -9 1 -56Q24 -6 0 0',vert(-56,56,'#ff8c2b',cream,'#ffef74'));dot(0,-15,6,'#fffde2',13)});glow(0,-22,37,'#ffee97a0')})
}
function vigil(){
 if(back){sky('#100e17','#321623','#10080e');glow(270,195,273,'#c756245c');for(let j=0;j<5;j++)at(270,112,1+j*.16,0,()=>path('M-141 311V137Q-138 44 0 0Q135 44 141 137V311',null,'#ffcd8222',2))
 ;[0,4,2,1,3].forEach(j=>candle(48+j*111,[694,803,749,719,838][j],[.94,1.27,1.5,1.12,1.36][j],j));flecks(47,'#ffc870a0',16)}
 rays(270,242,57,62,31,'#ffbd6680',phase*.11*0+sin(phase)*.12);cross(270,248,1.48,gold);glow(270,224,72,'#ffbb5877')
 let p=k-1+smooth((t-a.start+.14)/.34);if(!k)p=0
 const ms=A.map(s=>tFit(s.text,49,'Han',421,{maxLines:2,maxH:116})),maxH=max(...ms.map(m=>m.totalH||m.h)),stepY=max(101*(tv.lh||1),min(145,maxH+22))
 A.forEach((s,i)=>{let d=i-p,al=E(1.56-abs(d))*.6+.4*E(1-abs(d));if(al>0)at(270,473+stepY*d,1-.16*abs(d),0,()=>{tOptBox(0,0,s.text,49,'Han',421,16,9,{maxLines:2,maxH:116});label(s.text,0,0,49,'Han',abs(d)<.53?tAct(gold):tTc(cream),421,true,0,navy,{maxLines:2,maxH:116})},al)})
 let lineY=ms[k]?.lines.length>1?473+max(45,(ms[k].totalH||ms[k].h)*.5+16):518
 let w=170*E((t-a.start+.08)/(a.end-a.start));line(270-w,lineY,270+w,lineY,'#ffd480',1.6);glint(270+w,lineY,6)
}
let blessing,prayer;async function prepare(){[blessing,prayer]=await Promise.all(["mary-blessing.png","mary-prayer.png"].map(image))}
function mary(portrait,x,y,h){
 const w=portrait.width*h/portrait.height
 c.save()
 c.imageSmoothingEnabled=true
 c.imageSmoothingQuality='high'
 c.drawImage(portrait,x-w*.5,y-h/2,w,h)
 c.restore()
}
function rosary(){
 if(back){sky('#123764','#3279ab','#152c51','#091427');glow(264,237,270,'#a6e3ffaa');for(let j=0;j<42;j++)dot(rand(j)*540,966-rand(j+24)*212,42+rand(j+3)*65,'#ebf5ff11')}
 mary(blessing,270,229,342)
 let f=E((t-a.start+.12)/.38)
 const rm=tFit(a.text,83,'Dance',436,{maxH:230,rotMargin:16}),ch=max(228,(rm.totalH||rm.h)+64),cw=max(515,rm.w+72),uy=rm.lines.length>1?max(0,(rm.totalH-rm.h)*.5)+14:0
 at(270,487,1,-.07,()=>{tOptBox(0,0,a.text,83,'Dance',436,16,9,{maxH:230,rotMargin:16});c.save();c.beginPath();c.rect(-cw/2,-ch/2,cw*out(f),ch);c.clip();label(a.text,0,0,83,'Dance',tTc(cream),436,true,0,navy,{maxH:230,rotMargin:16});if(tv.hc){c.beginPath();c.rect(-cw/2,-ch/2,cw*u,ch);c.clip();label(a.text,0,0,83,'Dance',tv.hc,436,true,-1,navy,{maxH:230,rotMargin:16})}c.restore();path('M-175 '+(67+uy)+'Q-104 '+(35+uy)+' 182 '+(48+uy)+'Q-51 '+(41+uy)+' -175 '+(67+uy),gold);at(349*u-175,64+uy-16*sin(u*2),.68,1.18,()=>{path('M0 0Q-7 -35 4 -56Q24 -98 8 -119Q-27 -88 -13 -61L-5 -55L-13 -57Q-11 -33 -4 -28Z',vert(-119,119,cream,gold,'#cf8226'));path('M0 0Q-8 -71 9 -106',null,'#b77123',1.4);glint(0,0,10)},.93)})
 for(let i=0;i<=32;i++){let x=20+i*15.6,y=626+sin(PI*i/32)*87;let on=i<=32*(k+u)/4;if(i)line(x-15.6,626+sin(PI*(i-1)/32)*87,x,y,gold,1.1)
 dot(x,y,i%8?6:10,vert(y-7,13,on?'#fff':cream,on?gold:'#97c1d9',on?'#bd7426':'#547b9b'));dot(x-2,y-2.4,1.6,'#fff');if(on&&i>32*(k+u)/4-1)glint(x,y,17)}
 at(270,718,1,.1*sin(phase*2),()=>{line(0,0,0,44,gold,2);dot(0,21,6,gold);cross(0,76,1.08)})
}
function burst(x,y,r,m,color){
 if(m<.18){let l=m/.18;line(x,y+r*(1-l),x,y+r*(1.25-l),grad(x,y+r*(1-l),x,y+r*(1.25-l),cream,'#fff6c500'),2);glint(x,y+r*(1-l),7);return}
 m=(m-.18)/.82
 fade(E(1.3-m*1.35),()=>{glow(x,y,r*.81,'#ff984339')
 for(let j=0;j<48;j++){
 let a=j*T/48,z=r*(.53+.53*rand(j)),d=z*out(m*.81),v=z*out(m*.81-.09),b=r*m*m*.31
 line(x+sin(a)*v,y+cos(a)*v+b*.8,x+sin(a)*d,y+cos(a)*d+b,color,1.6)
 dot(x+sin(a)*d,y+cos(a)*d+b,j%5?1.35:3,cream)
 }})
}
function lotus(x,y,z){
 at(x,y,z,0,()=>{glow(0,0,106,'#ff884499');for(let j=-3;j<=3;j++)at(0,10,1,j*.43,()=>path('M0 0Q-23 -21 0 -61Q22 -21 0 0',vert(-61,61,cream,'#ffaf86','#cc3856'),gold,1));dot(0,3,21,'#ffdb88',8);glint(0,-18,9)})
}
function river(){
 if(back){sky('#090d39','#482362','#b55063','#21123f');heavens(74);box(0,651,540,309,vert(652,308,'#e77b72','#613062','#101138'))
 let y=657;for(let i=0;i<220;i++){let x=rand(i)*565-13,r=rand(i+39),h=y+r*300;line(x+sin(phase*2+i)*13,h,x+33*r,h,abs(x-270)<55?'#ffdb9f80':'#ffa8a747',1+r)}
 hills(632,17,'#281640',2);box(0,652,540,308,vert(652,308,'#a44968','#301b52','#120d38'))
 for(let i=0;i<140;i++){let x=rand(i)*558-9,h=656+rand(i+36)*308;line(x+sin(phase*2+i)*13,h,x+28*rand(i+321),h,abs(x-270)<55?'#ffdb9f90':'#ffa8a747',1+rand(i+8)*2)}
 for(let j=0;j<3;j++)lotus([74,270,459][j]+9*sin(phase+j),[739,810,718][j]+6*cos(phase*2+j),[.68,1.47,.76][j])}
 burst(125,191,112,(q*2+.28)%1,gold);burst(420,205,108,(q*2+.79)%1,'#82fcfe');burst(266,150,120,(q*2+.49)%1,'#faadb2')
 let p=k%2?1:0;let j=k-p,bCue=A[j+1]||A[j]
 const m0=tFit(A[j].text,57,'Moul',422,{maxLines:3,maxH:200}),m1=bCue!==A[j]?tFit(bCue.text,50,'Han',438,{maxLines:3,maxH:200}):null
 const divOff=m0.lines.length>1?max(68,(m0.totalH||m0.h)*.5+26):68
 const extra=(m0.lines.length>1||(m1&&m1.lines.length>1))?max(0,(m0.totalH*.5+(m1?.totalH||0)*.5+(divOff-68)+42)-157*(tv.lh||1)):0
 const y0=max(50+(m0.totalH||m0.h)*.5,375-extra*.35)
 at(270,y0,1,0,()=>{tOptBox(0,0,A[j].text,57,'Moul',422,16,9,{maxLines:3,maxH:200});label(A[j].text,0,0,57,'Moul',tAct(gold),422,true,0,navy,{maxLines:3,maxH:200});for(let d of [-1,1]){line(d*28,divOff,d*166,divOff,gold);star(d*176,divOff,7,gold)}glint(0,divOff,17)})
 if(bCue!==A[j]){let m=out((t-bCue.start+.19)/.44);at(270,min(900-(m1?.totalH||m1?.h||50)*.5,y0+157*(tv.lh||1)+extra),.85+m*.15,0,()=>{tOptBox(0,0,bCue.text,50,'Han',438,16,9,{maxLines:3,maxH:200});label(bCue.text,0,0,50,'Han',tTc(cream),438,true,0,navy,{maxLines:3,maxH:200})},m)}
}
function brush(x,y,w,h,v){at(x,y,1,-.06,()=>{for(let j=0;j<22;j++){let yy=h*(j/22-.5);line(-w/2+rand(j)*20,yy,w/2-rand(j+18)*27,yy+rand(j)*5,v,2+rand(j)*7)}})}
function impact(){
 if(back){sky('#08090e','#262c40');if(photo[0].naturalWidth){let s=1+.045*(1-cos(phase));at(270,480,s,0,()=>c.drawImage(photo[0],-270,-480,540,960))}box(0,0,540,960,'#05082060')}
 let idx=max(0,a.words.filter(w=>w.start<t+.045).length-1),active=a.words[idx]||a.words[0]||{word:a.text||' ',start:a.start,end:a.end},fin=idx===a.words.length-1
 let v=(t-active.start+.048),p=out(v/.14),s=1+sin(PI*E(v/.24))*.085
 at(270,314,1,.05*sin(phase*2),()=>{cross(0,0,1.2,cream);glow(0,-14,55,'#fff5c080')})
 let _rawW=String(active.word||' ').trimEnd(),txt=/[\u1000-\u109F]/.test(_rawW)?_rawW:_rawW.toUpperCase()
 const safeMax=min(414*(tv.wrapScale||1),max(180,(468-2*min(72,abs(tv.dx||0)*5.4)-16)/max(1,tv.scale||1)))
 let size=min(142,safeMax/(measure(txt,142,'Anton')||1)*142)
 let w=measure(txt,size,'Anton')
 at(270,487+25*(1-p),(.78+.22*p)*s,(1-p)*-.08,()=>{
 if(tv.boxOn!==false&&(fin||idx===0||tv.boxOn===true)){let paint=tv.bc||(fin?'#ffda28':'#ea3424');tBoxOp(()=>{at(0,0,1,-.06,()=>box(-w/2-12,-size*.61,w+24,size*1.27,paint,tRad(4)));if(!tv.bc&&(fin||idx===0))brush(0,1,w+64,size*1.36,paint)})}
 label(txt,0,0,size,'Anton',fin?tAct('#191521'):tTc('#ffffff'),417,!fin,fin?0:3,'#260d18',{singleLine:true,ignoreSafeClamp:true})
 })
 let old=k?A[k-1].text:''
 if(k){const om=tFit(old,33,'Be',400,{maxLines:2});let oy=487+max(153*(tv.lh||1),size*.68+(om.totalH||om.h)*.5+18);tOptBox(270,oy,old,33,'Be',400,16,9,{maxLines:2});label(old,270,oy,33,'Be',tTc(cream),400,true,3,'#231414',{maxLines:2})}
 for(let i=0;i<4;i++)box(201+i*36,724,29,5,i<=k?(tv.hc||'#ffdf38'):'#ffffff60',3)
}
function leaf(x,y,r,d,color){at(x,y,r,d,()=>path('M0 0Q-17 -12 0 -41Q16 -19 0 0',color))}
function pine(x,y,rot,l=1){
 at(x,y,l,rot,()=>{line(0,0,0,180,'#512a21',5)
 for(let i=0;i<25;i++)for(let d of [-1,1]){
 let x=d*(60-i*1.9),y=i*6.3
 line(0,y,x,y+40,'#183f34',4)
 for(let j=0;j<10;j++)line(x*j/10,y+4*j,x*j/10+d*(14+7*rand(i+j)),y+4*j+21,['#1b5546','#276653','#487f5a','#083e37'][(i+j)%4],2.4)}
 })
}
function bell(x,y,z,rot){at(x,y,z,rot,()=>{
 let brass=grad(-64,0,67,0,'#a25617','#fece68','#fff3b4','#d99227','#a04d0a','#ffd470')
 arc(0,0,10,gold,6);dot(0,123,68,'#83400e',14);dot(sin(phase*5)*21,128,15,brass)
 path('M-68 121Q-44 101 -43 63C-43 -9 43 -9 43 63Q44 101 68 121Q0 109 -68 121',brass,'#ffe29a',2)
 path('M-50 94Q0 84 50 94M-61 110Q0 99 61 110',null,'#a0491b',4);star(-12,62,18,cream,6);glint(-21,38,10)
 })}
function bells(){
 if(back){sky('#0a302d','#0a4137','#04211f');glow(270,331,335,'#3c896577');flecks(118,'#f4fbe997',23)
 for(let j=0;j<7;j++){pine(j*93, -52,.52*sin(j+phase)*.12+.5*cos(j),1.2);pine(93*j,999,PI+.59*sin(j),1.1)}
 for(let i=0;i<24;i++){let x=rand(i)*540,y=(i%2===0?58:870)+rand(i+75)*52;dot(x,y,7,'#df2831');dot(x-2,y-2,2,'#ffbbb1')}}
 let m=sin(phase*6)*.13
 bell(254,169,1,.47+m);bell(286,169,1,-.47+m)
 for(let d of [-1,1])at(270,171,d,0,()=>path('M0 0C84 -113 118 47 0 0',vert(-35,75,'#ff7670','#d21629','#7c0219'),gold,1.7))
 dot(270,171,14,'#e33633');glint(277,162,7)
 let p=out((t-a.start+.18)/.36)
 let r=k?1+(k-1)%2:0
 const bm=tFit(A[k-r].text,43,'Moul',405,{maxLines:2})
 let y=453,bh=max(123*(.6+.4*(tv.lh||1)),bm.lines.length>1?(bm.totalH||bm.h)+30:0)
 at(270,y,1,(1-p)*.11,()=>{
 if(tv.boxOn!==false)tBoxOp(()=>{
  path('M-257 -39L-186 -39V37L-259 59L-237 7ZM257 -39L186 -39V37L259 59L237 7Z',tFill('#8c1325'),gold,1.5)
  box(-227,-bh/2,454,bh,tFill(grad(-224,0,224,0,'#a70d24','#de2d3c','#af1527')),tRad(10));for(let d of [-1,1])line(-219,(bh/2-11)*d,219,(bh/2-11)*d,gold,1.5)
 })
 label(A[k-r].text,0,0,43,'Moul',tTc(cream),405,true,0,navy,{maxLines:2})})
 if(k){
  let curY=max(497,453+bh/2+10)
  for(let h=1;h<=r;h++){
   const hm=tFit(A[k-r+h].text,43,'Bat',420,{maxLines:2}),ly=curY+max(93*(tv.lh||1),(hm.totalH||hm.h)+24)*(h===1?1:0)+(h>1?max(93*(tv.lh||1),(hm.totalH||hm.h)+24):0)
   const useY=bm.lines.length>1||hm.lines.length>1?max(497+h*93*(tv.lh||1),453+bh/2+24+(h-1)*max(93*(tv.lh||1),(hm.totalH||hm.h)+26)+(hm.totalH||hm.h)/2):497+h*93*(tv.lh||1)
   at(270,useY,1,0,()=>{tOptBox(0,0,A[k-r+h].text,43,'Bat',420,16,9,{maxLines:2});label(A[k-r+h].text,0,0,43,'Bat',h===r?tAct(gold):tTc(cream),420,true,0,navy,{maxLines:2})},h===r?p:.78)
  }
 }
}
function blossom(x,y,z,angle,col='#f692a1'){at(x,y,z,angle,()=>{for(let i=0;i<5;i++)at(0,0,1,T*i/5,()=>path('M0 0C-31 -18 -8 -40 0 -33C15 -42 25 -13 0 0',vert(-35,35,'#fff2de',col,'#aa1d44')));dot(0,0,6,'#dc2844');for(let j=0;j<9;j++){let x=sin(j*2.4)*12,y=cos(j*2.4)*12;line(0,0,x,y,gold,1);dot(x,y,2,gold)}})}
function calendar(){
 if(back){sky('#710c1a','#da3933','#730719');dot(272,410,214,'#ffbd4724');for(let i=0;i<19;i++){arc(272,410,215+8*i,'#ffbf631e',1)}
 for(let i=0;i<27;i++)at(rand(i+4)*540+sin(phase+i)*25,(rand(i)*960+q*960)%960,1,phase*2+i,()=>dot(0,0,4,'#ffa3a4bc',11))
 path('M-14 387Q71 115 285 50M63 218L70 8M105 150Q231 66 412 120M316 975Q451 717 593 763',null,'#5d151c',10)
 for(let j=0;j<15;j++)blossom([16,51,116,84,85,170,240,211,340,414,414,461,516,363,532][j],[282,252,160,126,34,106,54,103,104,124,842,792,779,902,843][j],.54+rand(j)*.68,j+sin(phase)*.21)}
 let v=k?smooth((t-a.start+.19)/.39):1
 at(270,395,1,-.054,()=>{
 if(tv.boxOn!==false)tBoxOp(()=>{
  box(-151,-147,302,310,'#6f0d20',tRad(14));box(-153,-156,306,307,'#ffcc6c',tRad(14))
  box(-147,-150,294,286,tFill('#fff1d5'),tRad(12));box(-147,-154,294,67,tv.bc||'#af151c',tRad(8))
 })
 for(let x of [-90,-60,60,90]){dot(x,-132,8,'#400812');box(x-5,-172,10,43,gold,5)}
 label((language==='my'?'နှစ်သစ်  •  2027':(language==='km'?'ឆ្នាំថ្មី  •  2027':'TẾT  •  2027')),0,-114,24,'Be',tTc(cream),264,false,0,navy,{singleLine:true,ignoreSafeClamp:true})
 let nums=['01','02','03','04'];label(nums[k%4],0,21,190,'Anton',tv.hc||'#bd1321',236,false,0,navy,{singleLine:true,ignoreSafeClamp:true})
 if(v<1&&tv.boxOn!==false){c.save();c.translate(0,-87);c.scale(1,1-2*v);box(-148,0,296,223,tFill(vert(0,213,'#ffdbad','#fff5e1')),tRad(8));if(v<.51)label(nums[(k-1+4)%4],0,110,190,'Anton',tv.hc||'#ae1822',236,false,0,navy,{singleLine:true,ignoreSafeClamp:true});c.restore()}
 })
 at(270,656+(1-v)*19,.95+v*.05,-.055,()=>{const cm=tFit(a.text,74,'Lob',423,{maxLines:3,maxH:175,rotMargin:12}),uy=cm.lines.length>1?max(0,(cm.totalH-cm.h)*.5)+12:0;tOptBox(0,0,a.text,74,'Lob',423,16,9,{maxLines:3,maxH:175,rotMargin:12});label(a.text,0,0,74,'Lob',tTc(cream),423,true,3,'#8c0e19',{maxLines:3,maxH:175,rotMargin:12});path('M-134 '+(62+uy)+' Q22 '+(36+uy)+' 144 '+(52+uy)+'Q12 '+(46+uy)+' -134 '+(67+uy)+'Z',gold);glint(-135+275*u,62+uy-12*sin(u*2),10)})
}

function page(){
 if(back){sky('#071c53','#33699a','#051537');heavens();for(let j=0;j<36;j++)at(270,458,1,T*j/36+phase/36,()=>path('M0 -232Q-104 -485 0 -600Q91 -440 0 -232',null,'#f4e3a22b',2))}
 if(tv.boxOn!==false)at(265,466,1,0,()=>{
 tBoxOp(()=>{
  box(-219,-314,438,658,'#0a1f3880',tRad(88));box(-219,-327,438,658,tFill(vert(-327,658,'#fff2d9','#fffefa','#fcebc4')),tRad(88))
  for(let z of [0,7]){c.beginPath();c.roundRect(-208+z,-316+z,416-2*z,636-2*z,Math.max(1,tRad(78)-z));c.strokeStyle=z?'#bf9044':'#254a88';c.lineWidth=z?1:2;c.stroke()}
 })
 })
 mary(prayer,268,164,228)
 for(let d of [-1,1])for(let j=0;j<5;j++)leaf(265+d*(136+j*14),771-j*10,.8,-d*(1.4-j*.45),'#357d75')
 for(let j=0;j<6;j++)blossom([94,63,135,430,467,389][j],[765,720,789,765,720,789][j],[1.12,.74,.65][j%3],j+.13*sin(phase),'#c64d78')
 const realRows=A.filter(s=>String(s?.text||'').trim().length>0),useRows=realRows.length?realRows:A
 let realK=useRows.indexOf(a);if(realK<0)realK=max(0,useRows.length-1)
 const avail=395,pMaxH=useRows.length<=3?floor((avail-24*max(0,useRows.length-1))/max(1,useRows.length)):(useRows.length>4?68:84)
 let ms=useRows.map((s,j)=>tFit(s.text,j===0?37:j===5?39:35,j===0?'Moul':'Han',344,{maxLines:3,maxH:pMaxH}))
 const multi=useRows.length!==A.length||ms.some(m=>m.lines.length>1)
 let ys
 if(!multi){
  ys=useRows.map((_,j)=>326+j*76*(tv.lh||1)+(j>0?17*(tv.lh||1):0))
 }else{
  const sumH=ms.reduce((acc,m)=>acc+(m.totalH||m.h),0)
  if(sumH+14*max(0,useRows.length-1)>avail){
   const capH=max(36,(avail-14*max(0,useRows.length-1))/max(1,useRows.length))
   ms=useRows.map((s,j)=>tFit(s.text,j===0?37:j===5?39:35,j===0?'Moul':'Han',344,{maxLines:3,maxH:capH}))
  }
  const sH=ms.reduce((acc,m)=>acc+(m.totalH||m.h),0),gap=useRows.length>1?max(14,min(64,(avail-sH)/(useRows.length-1))):0
  ys=[];let curY=useRows.length<=3?max(312+(ms[0]?.totalH||35)/2,500-(sH+gap*max(0,useRows.length-1))/2+(ms[0]?.totalH||35)/2):(312+(ms[0]?.totalH||ms[0]?.h||35)/2)
  for(let j=0;j<useRows.length;j++){
   ys.push(curY)
   if(j+1<useRows.length)curY+=(ms[j].totalH||ms[j].h)/2+gap+(ms[j+1].totalH||ms[j+1].h)/2
  }
 }
 useRows.forEach((s,j)=>{let y=ys[j],defCol=j===0?'#194788':j===5?'#a62c3d':'#242941';label(s.text,265,y,j===0?37:j===5?39:35,j===0?'Moul':'Han',j===realK?tAct(defCol):tTc(defCol),344,false,0,navy,{maxLines:3,maxH:multi?(ms[j].totalH||ms[j].h)*1.05:0})})
 let p=realK===0?0:realK-1+smooth((t-a.start+.15)/.34),i0=min(ys.length-1,max(0,Math.floor(p))),i1=min(ys.length-1,i0+1),y=ys[i0]+(ys[i1]-ys[i0])*(p-Math.floor(p))
 let w=128*(1-u),sepY=useRows.length>1?(multi?(ys[0]+(ms[0].totalH||ms[0].h)/2+ys[1]-(ms[1].totalH||ms[1].h)/2)/2:375):(ys[0]+(ms[0].totalH||ms[0].h)/2+18)
 path('M104 '+sepY+'Q258 '+(sepY-6)+' 426 '+sepY,null,'#c4913e',1.3);star(265,sepY-1,9,'#cb8531')
 for(let d of [-1,1])star(265+d*184,y,8,'#bf7432')
 const ulOff=multi?max(33*(tv.lh||1),(ms[i0].totalH||ms[i0].h)/2+12):33*(tv.lh||1)
 if(realK)line(137,y+ulOff,393-w*2,y+ulOff,'#d5a052',2)
}
function ornament(x,y,z,ang){
 at(x,0,z,ang,()=>{line(0,0,0,y-41,gold,1.6);box(-10,y-51,20,16,gold,3)
 dot(0,y,41,grad(-39,0,40,0,'#6e0721','#ed3647','#b40d27','#64031a'));arc(0,y,41,gold,1)
 star(0,y,24,gold,8);star(0,y,11,cream);glint(-17,y-23,8)})
}
function song(){
 if(back){sky('#022a35','#005660','#011726');flecks(116,'#c4efff',16)
 for(let i=0;i<22;i++){let x=rand(i)*585-18,y=739+rand(i+56)*194;pine(x,y+169,PI,1.1+rand(i+3)*.59)}
 for(let j=0;j<7;j++)ornament(45+j*77,[305,287,129,269,123,344,217][j],.7+rand(j)*.45,sin(phase*2+j)*.05)
 }
 const sy=x=>615+sin(x/92+phase*2)*30
 for(let j=0;j<5;j++){c.beginPath();for(let x=0;x<550;x+=5)c.lineTo(x,sy(x)+j*10);c.strokeStyle='#ffd88089';c.lineWidth=1.5;c.stroke()}
 for(let n=0;n<12;n++){let x=(n*50-q*600+600)%600-30,y=sy(x)+10*(n%5);at(x,y,1,-.32,()=>{dot(0,0,8,gold,5);line(7,0,15,-29,gold,2)})}
 let y=467;tOptBox(270,y,a.text,58,'Be',426,16,9,{maxLines:3});let [xx,yy]=words(a,y,'Be',58,tTc(cream),tHc('#ffe963'),2)
 glint(xx,sy(xx)-14-abs(sin(u*PI*a.words.length))*39,17)
 label('♪',xx,yy-56-14*abs(sin(PI*u*a.words.length)),38,'serif',gold,55,true,0,navy,{singleLine:true,ignoreSafeClamp:true})
}
function dawn(){
 let x=291+25*sin(phase),y=367+61*cos(phase)
 if(back){sky('#4d7097','#ffa565','#ffeac4','#2c5271');glow(x,y,258,'#fff9bc');dot(x,y,79,'#fff9d8')
 at(x,y,1,phase/19,()=>{for(let i=0;i<19;i++)at(0,0,1,i*T/19,()=>path('M0 0L-43 -534L50 -534Z','#fff8ce18'))})
 ;['#b97566','#885665','#5b455c','#332f48','#181c31'].forEach((col,j)=>hills(486+j*65,45,col,j*1.76))
 for(let j=0;j<8;j++){let b=sin(phase+j)*10;at((q*788+j*79)%788-90,135+rand(j)*164+b,.48+rand(j)*.62,0,()=>path('M-20 '+b+'Q-5 -4 0 4Q7 -5 20 '+b,null,'#614146',2.2))}
 }
 cross(262,395,3.68,back?'#311e2a':gold);glow(288,353,97,'#fff0a19a');glint(283,350,18+sin(phase*4)*6)
 const mCur=tFit(a.text,57,'Koulen',435,{maxLines:3,maxH:185}),mPrev=k?tFit(A[k-1].text,32,'Bat',390,{maxLines:2,maxH:105}):null
 const extraUp=(mPrev&&(mPrev.lines.length>1||mCur.lines.length>1))?max(0,(mPrev.totalH+mCur.totalH)*.56+24-93*(tv.lh||1)):0
 let m=out((t-a.start+.12)/.45),py=max(50+(mPrev?.totalH||32)*.5,656-93*(tv.lh||1)-extraUp)
 if(k){tOptBox(263,py,A[k-1].text,32,'Bat',390,16,9,{maxLines:2,maxH:105});label(A[k-1].text,263,py,32,'Bat',tTc('#fff3d7'),390,true,4,'#4c2434',{maxLines:2,maxH:105})}
 let v=grad(50,0,490,0,cream,gold,cream)
 at(263,656+31*(1-m),.89+.11*m,0,()=>{tOptBox(0,0,a.text,57,'Koulen',435,16,9,{maxLines:3,maxH:185});label(a.text,0,0,57,'Koulen',tAct(v),435,true,5,'#321c2c',{maxLines:3,maxH:185})},m)
 let lineY=mCur.lines.length>1?max(732,656+(mCur.totalH||mCur.h)*.5+24):732
 let span=189*smooth(u*1.5);line(263-span,lineY,263+span,lineY,gold,2);glint(263,lineY,12)
}
let photo=[];
const styles=[stable,vigil,rosary,river,impact,bells,calendar,page,song,dawn]
function render(canvas,i,time,bg=0,adj=currentAdj){
 c=canvas.getContext('2d');I=i;L=tracks[i].previewSec;t=(time%L+L)%L;q=t/L;phase=T*q;A=tracks[i].segments;k=max(0,A.filter(v=>v.start<=t+.14).length-1);a=A[k];u=E((t-a.start)/(a.end-a.start));tv=adj||{}
 c.save();c.setTransform(canvas.width/540,0,0,canvas.height/960,0,0);c.clearRect(0,0,540,960)
 c.lineJoin=c.lineCap='round';back=bg===0
 try{
  if(bg>0&&bg<4){if(photo[bg-1].naturalWidth)c.drawImage(photo[bg-1],0,0,540,960);box(0,0,540,960,bg===1?vert(60,840,'#03101f49','#03081787','#050817a8','#07091788','#030b1a44'):'#07142991')}
  if(bg===4)box(0,0,540,960,'#17191f')
  let last=L-t
  if(bg!==5){styles[i]();if(last<.38||t<.22)fade(1-smooth(min(last/.38,t/.22)),()=>box(0,0,540,960,'#090d1d'))}
  else fade(smooth(min(last/.38,t/.22)),styles[i])
 }finally{
  if('letterSpacing' in c)c.letterSpacing='0px'
  c.restore()
 }
}
return {render,prepare}





})();

function _mergeStyleDefaultsIntoAdj(style,adj){
 const a=Object.assign({},adj||{});
 if(!a.font&&style?.typography?.font_family)a.font=style.typography.font_family;
 if(a.dy===undefined&&a.pos_y===undefined&&style?.selection?.[0]==='D'&&Number.isFinite(Number(style?.layout?.pos_y_norm))){
  a.pos_y=Number(style.layout.pos_y_norm);
 }
 if(a.single_line===undefined&&(style?.single_line===true||Number(style?.layout?.wrap_lines)===1)){
  a.single_line=true;
 }
 return a;
}
function prepare(style,lang,adj={}){
 lang=(lang==='my'||!lang)?'my':(lang==='km'?'km':'vi');
 adj=_mergeStyleDefaultsIntoAdj(style,adj);
 const id=style?.selection,key=id?.[0]
 if(style?.png)return cached(id,async()=>stills.set(id,await image(style.png.split('/').pop())))
 const defFam=fontName(lang),spec=resolveFontSpec(adj?.font,lang)
 const engineKey=key==='B'?'ring':key==='C'?'ten':'carol'
 const tasks=[
  cached(lang,()=>loadFont(lang)),
  cached(engineKey,key==='B'?Ring.prepare:key==='C'?Ten.prepare:Carol.prepare)
 ]
 if(adj?.font&&spec.family!==defFam){
  tasks.push(cached('font:'+spec.family,()=>loadFontSpec(spec)))
 }
 return Promise.all(tasks)
}
function fill(a){
 if(a.words?.length)return a
 const raw=String(a.text||' ')
 const isKm=(language==='km'||language==='my')||/[\u1780-\u17FF\u19E0-\u19FF]/.test(raw)
 const words=adventSplitWords(raw,isKm)
 if(!words.length)words.push(' ')
 const dt=(a.end-a.start)/words.length
 return {...a,text:raw,words:words.map((word,i)=>({word,start:a.start+i*dt,end:a.start+(i+1)*dt}))}
}
function buildTextCues(text,dur){
 const lines=String(text||'').split(/\r?\n/).map(s=>s.trim()).filter(Boolean)
 if(!lines.length)return null
 if(lines.length===1)return [{start:0.16,end:Math.max(1.2,dur-0.25),text:lines[0],_timeUnit:'sec'}]
 const usable=Math.max(1.2,dur-0.45),step=usable/lines.length
 return lines.map((ln,idx)=>({start:0.2+idx*step,end:0.2+(idx+1)*step-0.04,text:ln,_timeUnit:'sec'}))
}
function segment(input,count,t,dur){
 let i=0
 while(i+count<input.length&&input[i+count].start<=t)i+=count
 const part=input.slice(i,i+count),p0=part[0].start
 let end=Math.max(p0+.1,input[i+count]?.start??part.at(-1).end+.2)
 const rawSpan=Math.max(.1,end-p0),estRate=dur/rawSpan
 if(input[i+count]&&estRate>1.375)end+=rawSpan*(.04/dur)
 const pre=Math.min(.16,.22/Math.max(1,estRate))
 const start=p0-pre
 const r=dur/Math.max(.1,end-start)
 const at=v=>{
  if(v<p0&&estRate>1.375)return Math.max(.04,pre*r*Math.max(0,(v-(p0-.16))/.16))
  return (v-start)*r
 }
 const rows=part.map(fill).map(a=>({...a,start:at(a.start),end:at(a.end),words:a.words.map(w=>({...w,start:at(w.start),end:at(w.end)}))}))
 rows._contNext=Boolean(input[i+count])&&(input[i+count].start-part.at(-1).end)<.12
 while(rows.length<count)rows.push({text:' ',start:dur+rows.length,end:dur+rows.length+.1,words:[{word:' ',start:dur+rows.length,end:dur+rows.length+.1}]})
 return [rows,Math.max(0,Math.min(dur-.001,at(t)))]
}
const buffers=new WeakMap()
function draw(canvas,style,t,lang,adj={},input){
 lang=(lang==='my'||!lang)?'my':(lang==='km'?'km':'vi');
 adj=_mergeStyleDefaultsIntoAdj(style,adj);
 const ov=parseAdj(adj,lang)
 let id=style.selection,key=id[0],i=Number(id.slice(1))-1
 let job=style.png?id:key==='B'?'ring':key==='C'?'ten':'carol'
 let defFam=fontName(lang),needCustom=!style.png&&ov.fontSpec.family!==defFam,customKey='font:'+ov.fontSpec.family
 if(!ready.has(job)||(!style.png&&(!ready.has(lang)||(needCustom&&!ready.has(customKey))))){
  let ctx=canvas.getContext('2d')
  ctx.save();ctx.setTransform(1,0,0,1,0,0);ctx.clearRect(0,0,canvas.width,canvas.height);ctx.restore()
  const stamp=canvas._adventStamp=id+'|'+ov.fontSpec.family
  canvas._adventLatest={style,t,lang,adj,input}
  if(canvas._adventJob!==stamp){
   canvas._adventJob=stamp
   prepare(style,lang,adj).then(()=>{
    if(canvas._adventJob===stamp)canvas._adventJob=null
    const latest=canvas._adventLatest
    if(latest&&canvas._adventStamp===stamp&&(canvas.isConnected!==false))draw(canvas,latest.style,latest.t,latest.lang,latest.adj,latest.input)
   }).catch(e=>{if(canvas._adventJob===stamp)canvas._adventJob=null;console.error(e)})
  }
  return
 }
 canvas._adventStamp=id+'|'+ov.fontSpec.family
 language=lang;currentFont=ov.fontSpec.family;currentAdj=ov;custom=null
 let w=canvas.width,h=canvas.height,ctx=canvas.getContext('2d')
 ctx.save();ctx.setTransform(1,0,0,1,0,0);ctx.clearRect(0,0,w,h);ctx.restore()
 let target=buffers.get(canvas)
 if(!target||target.width!==w||target.height!==h){target=create(w,h);buffers.set(canvas,target)}
 let effInput=input?.length?input:null,wrapTextLoop=false
 if(!effInput&&ov.text&&!style.png){
  const dur=key==='C'?tracks[i].previewSec:8
  effInput=buildTextCues(ov.text,dur)
  wrapTextLoop=true
  t=((t%dur)+dur)%dur
 }
 if(!wrapTextLoop&&effInput?.length&&(t<effInput[0].start-.16||t>effInput.at(-1).end+.15))return
 if(style.png){
  let pic=stills.get(id),scale=Math.min(.84*w/pic.width,.85*h/pic.height)
  let g=target.getContext('2d');g.clearRect(0,0,w,h);g.drawImage(pic,(w-pic.width*scale)/2,(h-pic.height*scale)/2,pic.width*scale,pic.height*scale)
 }else {
  if(effInput?.length)[custom,t]=segment(effInput,key==='C'?tracks[i].vi.length:4,t,key==='C'?tracks[i].previewSec:8)
  if(key==='B')Ring.draw(target,t,i,lang,0,true,ov)
  else if(key==='C'){
   tracks[i].segments=custom||tracks[i][lang].map(fill)
   Ten.render(target,i,t,5,ov)
  }else Carol.render(target,t,{lang,sub:Carol.subAt(key==='D'?0:1,i),edge:-1,fx:-1,background:false,adj:ov,...(custom?{cues:custom}:{})})
 }
 ctx.save();ctx.setTransform(1,0,0,1,0,0);ctx.translate(w*(.5+ov.dx/100),h*(.5+ov.dy/100));ctx.scale(ov.scale,ov.scale);ctx.drawImage(target,-w/2,-h/2);ctx.restore()
}
global.Advent={draw,prepare}
})(globalThis)
