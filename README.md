# analog2uvc
A simple way to transform your analog video to digital with the lowest latency possible. **This is an on going project in which i had problems with the firmware syncing the video when the drone lose signal, causing the video to black out when the rssi is too low (instead of showing the normal analog noise), right now i fixed it widely, but is not fixed fully yet, but before building it, i want you to be aware of this problem.**

# Products needed
 - The main product is the **ms2107**, a video and audio IC with ADCs integrated in order to transform the analog video and output it as digital via USB 2.0. Luckily aliexpress, have the perfect product for it, without having to make any pcb solder or difficult mounting. Just get this mounted PCB (if not available search for another store): [CVBS To USB Capture AV CVBS (MS2107)](https://a.aliexpress.com/_EyIIVRu). I bougth the usb-c version, but you can select whatever you want, the 3d printed mounting case is compatible with both. If you are using quest headsets: you can try an usb-c splitter in order to separate the data and the charging if you have external battery or strap, something like this (i did not try it myself, so buy it by your own risk, with this model you should purchase the usb-a (normal usb) ms2107 pcb): [USB-C to USB-A(data) and USB-C(power)](https://a.aliexpress.com/_ExuUcmE).
<img width="1920" height="2560" alt="image" src="https://github.com/user-attachments/assets/8f516727-706e-4e30-8fd9-63946cf6eb88" />

 - The second thing is a 1 x 9 header pin or even 3 jumper cables in order to connect the external FPV diversity module.
<img width="1000" height="1000" alt="image" src="https://github.com/user-attachments/assets/172e548e-2cd6-418b-a0a5-44525884551b" />

 - Short cable or adapter to connect the pcb to the headset or other device, if you have a log cable like my is pretty uncomfortable and the latency could be worse, just get the shortest cable you can example: [90 degrees usbc to usbc](https://es.aliexpress.com/item/1005005371248824.html).
   
 - The 3d printed parts are the third thing needed, you can just mount it wherever you want.
<img width="1920" height="2560" alt="5801176846442369761" src="https://github.com/user-attachments/assets/9bf81b8c-2381-4ab6-91f4-aa2ce290463d" /><img width="1920" height="2560" alt="5801176846442369750" src="https://github.com/user-attachments/assets/2df8a715-bc8c-45fe-85ee-603cdee358c3" />

 - Optionally you can search for a slim heatsink that can go in the case and put it on the ms2107, it gets pretty hot when running for a while. You can even make one with a coke can in order to disipate some heat.

# Steps
1. With the 3d printed parts, take the case and pass the cables the module comes with and pass them througth the header pin's hole. Solder them like in the image, normally the pinout for the diversity modules is universal, but make sure yours is the same. Bend the header pins if once you connect the module it stays up higher.
<img width="1920" height="2560" alt="image" src="https://github.com/user-attachments/assets/0c8ef276-e291-4554-865d-937080fd9958" /> 

3. Just connect the ms2107 pcb to the cables and insert it in the case, next connect the module and put the cover for it.
<img width="1920" height="2560" alt="image" src="https://github.com/user-attachments/assets/b74cbf97-b2eb-4306-b807-6b2e3bdf2ef5" /> <img width="1920" height="2560" alt="image" src="https://github.com/user-attachments/assets/e242f135-65d9-48fd-b973-7e14e1146cd0" />

5. Now we have to flash the almost fixed firmware. Connect the ms2107 to the pc, check if it is connected with the command
6. Lastly, connect it to an uvc app in your device. Once connected, i usually select the **800 x 600 resolution and 60fps in MJPEG**. If you are using meta quest, download **HDMILink on the meta store** and use it as your main uvc app.
<img width="2560" height="1920" alt="image" src="https://github.com/user-attachments/assets/b7b50034-de03-45c7-b410-39ebb6988fee" />

8. **ENJOY!**
