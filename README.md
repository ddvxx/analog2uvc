# analog2uvc
A simple way to transform your analog video to digital with the lowest latency possible. **This is an on going project in which i had problems with the firmware syncing the video when the drone lose signal, causing the video to black out when the rssi is too low (instead of showing the normal analog noise), right now i fixed it widely, but is not fixed fully yet, but before building it, i want you to be aware of this problem.**

# Products needed
 - The main product is the **ms2107**, a video and audio IC with ADCs integrated in order to transform the analog video and output it as digital via USB 2.0. Luckily aliexpress, have the perfect product for it, without having to make any pcb solder or difficult mounting. Just get this mounted PCB (if not available search for another store): [CVBS To USB Capture AV CVBS (MS2107)](https://a.aliexpress.com/_EyIIVRu). I bougth the usb-c version, but you can select whatever you want, the 3d printed mounting case is compatible with both. If you are using quest headsets: you can try an usb-c splitter in order to separate the data and the charging if you have external battery or strap, something like this (i did not try it myself, so buy it by your own risk, with this model you should purchase the usb-a (normal usb) ms2107 pcb): [USB-C to USB-A(data) and USB-C(power)](https://a.aliexpress.com/_ExuUcmE).
 - The second thing is a 1 x 9 header pin or even 3 jumper cables in order to connect the external FPV diversity module.
 - Short cable or adapter to connect the pcb to the headset or other device, if you have a log cable like my is pretty uncomfortable and the latency could be worse, just get the shortest cable you can.
 - The 3d printed parts are the third thing needed, you can just mount it wherever you want.
 <img width="500" height="500" alt="5801176846442369761" src="https://github.com/user-attachments/assets/c36eaf83-c535-4dde-8eea-3a8d387af895" />
 <img width="500" height="500" alt="5801176846442369750" src="https://github.com/user-attachments/assets/9c52d18e-b566-484d-b680-6fcab7c83832" />


 - Optionally you can search for a slim heatsink that can go in the case and put it on the ms2107, it gets pretty hot when running for a while. You can even make one with a coke can in order to disipate some heat.

# Steps
1. With the 3d printed parts, take the case and pass the cables the module comes with and pass them througth the header pin's hole. Solder them like in the image, normally the pinout for the diversity modules is universal, but make sure yours is the same.
2. Just connect the ms2107 pcb to the cables and insert it in the case, next connect the module and put the cover for it.
3. Now we have to flash the almost fixed firmware. 
